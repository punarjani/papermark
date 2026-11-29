"""Admin review, correction and final approval (docs/01 §5.5a, docs/03 §7a; ADR 0006).

* Corrections change only `result_question_marks` (reason mandatory, `admin_correction`),
  never the teacher's valuation; each change is written to `question_mark_history` and the
  audit log, and totals are recomputed by the engine.
* Approval requires the source valuation to be teacher-submitted (checked here and by the
  `submission_results` trigger). Approved results are read-only until reopened.
* All operations run in the administrator's RLS-scoped transaction and use `If-Match` on the
  result version where they change marks.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import ColumnElement, func, or_, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    AIEvaluation,
    Annotation,
    EvaluationSession,
    Exam,
    ExamQuestion,
    MarkSource,
    Profile,
    QuestionMark,
    QuestionMarkHistory,
    ResultMethod,
    ResultQuestionMark,
    ResultStatus,
    SessionStatus,
    Submission,
    SubmissionPage,
    SubmissionResult,
    SubmissionStatus,
)
from app.db.session import Database
from app.marks.engine import MarkValue, Totals, compute_totals
from app.schemas.ai import AIEvaluationOut
from app.schemas.results import (
    BulkApproveOut,
    CorrectionsIn,
    ResultDetail,
    ResultList,
    ResultListItem,
    ResultMarkOut,
)
from app.schemas.submissions import PageOut
from app.schemas.workspace import AnnotationOut, HistoryOut, SessionOut
from app.services.evaluation import db_message
from app.services.jobs import enqueue_pdf
from app.services.workspace import _paper, _totals_out
from app.storage.client import ANSWER_SCRIPTS, Storage


def _not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Result not found")


async def _result(
    session: AsyncSession, result_id: uuid.UUID, lock: bool = False
) -> SubmissionResult:
    stmt = select(SubmissionResult).where(SubmissionResult.id == result_id)
    if lock:
        stmt = stmt.with_for_update().execution_options(populate_existing=True)
    r = await session.scalar(stmt)
    if r is None:
        raise _not_found()
    return r


async def _context(
    session: AsyncSession, r: SubmissionResult
) -> tuple[Submission, Exam, EvaluationSession | None]:
    sub = await session.scalar(select(Submission).where(Submission.id == r.submission_id))
    exam = await session.scalar(select(Exam).where(Exam.id == sub.exam_id)) if sub else None
    if sub is None or exam is None:
        raise _not_found()
    es = (
        await session.scalar(
            select(EvaluationSession)
            .where(EvaluationSession.id == r.source_session_id)
            .execution_options(populate_existing=True)
        )
        if r.source_session_id
        else None
    )
    return sub, exam, es


async def _result_totals(session: AsyncSession, r: SubmissionResult, exam: Exam) -> Totals:
    defs, _ = await _paper(session, exam.id)
    rows = await session.scalars(
        select(ResultQuestionMark)
        .where(ResultQuestionMark.result_id == r.id)
        .execution_options(populate_existing=True)
    )
    values = {m.exam_question_id: MarkValue(m.awarded_marks, m.not_attempted) for m in rows}
    return compute_totals(defs, values, exam.total_max_marks)


def _check_version(r: SubmissionResult, if_match: int | None) -> None:
    if if_match is None:
        raise AppError(428, "PRECONDITION_REQUIRED", "Send the result version in If-Match")
    if if_match != r.version:
        raise AppError(
            409,
            "VERSION_CONFLICT",
            "This result was changed by someone else. Reload to see the latest marks.",
            [{"field": "version", "issue": "stale", "message": str(r.version)}],
        )


# ------------------------------------------------------------------------------ reads


async def list_results(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, status: ResultStatus | None
) -> ResultList:
    async with db.user_tx(admin.claims_json) as session:
        exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
        if exam is None:
            raise AppError(404, "NOT_FOUND", "Exam not found")
        corrected = (
            select(func.count())
            .where(
                ResultQuestionMark.result_id == SubmissionResult.id,
                ResultQuestionMark.source == MarkSource.admin_correction,
            )
            .correlate(SubmissionResult)
            .scalar_subquery()
        )
        stmt = (
            select(SubmissionResult, Submission, EvaluationSession, Profile, corrected)
            .join(Submission, Submission.id == SubmissionResult.submission_id)
            .outerjoin(
                EvaluationSession, EvaluationSession.id == SubmissionResult.source_session_id
            )
            .outerjoin(Profile, Profile.id == EvaluationSession.teacher_id)
            .where(Submission.exam_id == exam_id)
            .order_by(Submission.register_number)
        )
        rows = list((await session.execute(stmt)).all())
        counts: dict[str, int] = {}
        items = []
        for r, sub, es, teacher, n_corr in rows:
            counts[r.status.value] = counts.get(r.status.value, 0) + 1
            if status is not None and r.status is not status:
                continue
            items.append(
                ResultListItem(
                    id=r.id,
                    submission_id=sub.id,
                    register_number=sub.register_number,
                    student_name=sub.student_name,
                    teacher_id=es.teacher_id if es else None,
                    teacher_name=teacher.full_name if teacher else None,
                    session_id=es.id if es else None,
                    session_status=es.status if es else None,
                    status=r.status,
                    method=r.method,
                    total=r.total,
                    max=exam.total_max_marks,
                    corrected=bool(n_corr),
                    version=r.version,
                    submitted_at=es.submitted_at if es else None,
                    approved_at=r.approved_at,
                )
            )
        return ResultList(items=items, counts=counts)


async def get_result(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    result_id: uuid.UUID,
    ctx: AuditContext,
) -> ResultDetail:
    async with db.user_tx(admin.claims_json) as session:
        r = await _result(session, result_id)
        sub, exam, es = await _context(session, r)
        questions = {
            q.id: q
            for q in await session.scalars(
                select(ExamQuestion).where(ExamQuestion.exam_id == exam.id)
            )
        }
        _, leaves = await _paper(session, exam.id)
        result_marks = {
            m.exam_question_id: m
            for m in await session.scalars(
                select(ResultQuestionMark).where(ResultQuestionMark.result_id == r.id)
            )
        }
        teacher_marks = (
            {
                m.exam_question_id: m
                for m in await session.scalars(
                    select(QuestionMark).where(QuestionMark.session_id == es.id)
                )
            }
            if es
            else {}
        )
        marks = []
        for qid in leaves:
            rm = result_marks.get(qid)
            tm = teacher_marks.get(qid)
            marks.append(
                ResultMarkOut(
                    exam_question_id=qid,
                    number=questions[qid].number,
                    max_marks=questions[qid].max_marks,
                    awarded_marks=rm.awarded_marks if rm else None,
                    not_attempted=rm.not_attempted if rm else False,
                    source=rm.source if rm else MarkSource.manual,
                    correction_reason=rm.correction_reason if rm else None,
                    teacher_awarded=tm.awarded_marks if tm else None,
                    teacher_not_attempted=tm.not_attempted if tm else False,
                    teacher_comment=tm.comment if tm else None,
                    updated_at=rm.updated_at if rm else None,
                )
            )
        mark_ids = [m.id for m in result_marks.values()]
        hist_filter: ColumnElement[bool] = QuestionMarkHistory.result_question_mark_id.in_(mark_ids)
        if es:
            hist_filter = or_(hist_filter, QuestionMarkHistory.session_id == es.id)
        history = [
            HistoryOut.model_validate(h)
            for h in await session.scalars(
                select(QuestionMarkHistory)
                .where(hist_filter)
                .order_by(QuestionMarkHistory.changed_at)
            )
        ]
        pages = [
            PageOut.model_validate(p)
            for p in await session.scalars(
                select(SubmissionPage)
                .where(SubmissionPage.submission_id == sub.id)
                .order_by(SubmissionPage.page_number)
            )
        ]
        annotations = (
            [
                AnnotationOut.model_validate(a)
                for a in await session.scalars(
                    select(Annotation)
                    .where(Annotation.session_id == es.id, Annotation.deleted_at.is_(None))
                    .order_by(Annotation.page_number, Annotation.z_index)
                )
            ]
            if es
            else []
        )
        teacher = (
            await session.scalar(select(Profile).where(Profile.id == es.teacher_id)) if es else None
        )
        file_url = None
        if sub.original_path:
            file_url = await storage.signed_download_url(
                ANSWER_SCRIPTS, sub.original_path, settings.signed_download_seconds
            )
            await write_audit(
                session,
                ctx,
                action="submission.download_url",
                entity_type="submission",
                entity_id=sub.id,
                exam_id=exam.id,
            )
        totals = await _result_totals(session, r, exam)
        ai_rows = [
            AIEvaluationOut.model_validate(a)
            for a in await session.scalars(
                select(AIEvaluation)
                .where(AIEvaluation.submission_id == sub.id)
                .order_by(AIEvaluation.exam_question_id, AIEvaluation.created_at.desc())
                .ext(distinct_on(AIEvaluation.exam_question_id))
            )
        ]
        return ResultDetail(
            id=r.id,
            exam_id=exam.id,
            exam_title=exam.title,
            marks_step=exam.marks_step,
            submission_id=sub.id,
            register_number=sub.register_number,
            student_name=sub.student_name,
            teacher_id=es.teacher_id if es else None,
            teacher_name=teacher.full_name if teacher else None,
            status=r.status,
            method=r.method,
            total=r.total,
            totals=_totals_out(totals),
            version=r.version,
            approved_by=r.approved_by,
            approved_at=r.approved_at,
            withheld_reason=r.withheld_reason,
            session=SessionOut.model_validate(es) if es else None,
            marks=marks,
            history=history,
            file_url=file_url,
            file_url_expires_in=settings.signed_download_seconds,
            pages=pages,
            annotations=annotations,
            ai_suggestions=ai_rows,
        )


# ----------------------------------------------------------------------------- writes


async def correct_marks(
    db: Database,
    admin: CurrentUser,
    result_id: uuid.UUID,
    body: CorrectionsIn,
    if_match: int | None,
    ctx: AuditContext,
) -> int:
    """Apply corrections; returns the new result version."""
    async with db.user_tx(admin.claims_json) as session:
        r = await _result(session, result_id, lock=True)
        if r.status is ResultStatus.approved:
            raise AppError(409, "INVALID_STATE", "An approved result is read-only; reopen it first")
        _check_version(r, if_match)
        _, exam, es = await _context(session, r)
        if es is None or es.status is not SessionStatus.submitted:
            raise AppError(
                409, "INVALID_STATE", "The valuation was reopened; wait for the teacher to resubmit"
            )
        _, leaves = await _paper(session, exam.id)
        existing = {
            m.exam_question_id: m
            for m in await session.scalars(
                select(ResultQuestionMark)
                .where(ResultQuestionMark.result_id == r.id)
                .execution_options(populate_existing=True)
            )
        }
        problems: list[dict[str, Any]] = []
        seen: set[uuid.UUID] = set()
        for i, c in enumerate(body.marks):
            q = leaves.get(c.exam_question_id)
            if q is None or c.exam_question_id in seen:
                problems.append(
                    {
                        "field": f"marks[{i}]",
                        "issue": "unknown_question",
                        "message": "Unknown or repeated question",
                    }
                )
            elif c.awarded_marks is not None and (
                c.awarded_marks > q.max_marks or c.awarded_marks % exam.marks_step != 0
            ):
                problems.append(
                    {
                        "field": f"marks[{i}]",
                        "issue": "range",
                        "message": f"Question {q.number}: marks must be 0..{q.max_marks} in steps "
                        f"of {exam.marks_step}",
                    }
                )
            seen.add(c.exam_question_id)
        if problems:
            raise AppError(422, "VALIDATION_ERROR", str(problems[0]["message"]), problems)

        changes = []
        try:
            for c in body.marks:
                before = existing.get(c.exam_question_id)
                old = (before.awarded_marks, before.not_attempted) if before else (None, False)
                if old == (c.awarded_marks, c.not_attempted):
                    continue
                if before is None:
                    row = ResultQuestionMark(
                        result_id=r.id,
                        exam_question_id=c.exam_question_id,
                        awarded_marks=c.awarded_marks,
                        not_attempted=c.not_attempted,
                        source=MarkSource.admin_correction,
                        correction_reason=c.correction_reason,
                        updated_by=admin.id,
                    )
                    session.add(row)
                    await session.flush()
                    mark_id = row.id
                else:
                    await session.execute(
                        update(ResultQuestionMark)
                        .where(ResultQuestionMark.id == before.id)
                        .values(
                            awarded_marks=c.awarded_marks,
                            not_attempted=c.not_attempted,
                            source=MarkSource.admin_correction,
                            correction_reason=c.correction_reason,
                            updated_by=admin.id,
                        )
                    )
                    mark_id = before.id
                session.add(
                    QuestionMarkHistory(
                        result_question_mark_id=mark_id,
                        exam_question_id=c.exam_question_id,
                        old_awarded=old[0],
                        new_awarded=c.awarded_marks,
                        old_not_attempted=old[1],
                        new_not_attempted=c.not_attempted,
                        source=MarkSource.admin_correction,
                        reason=c.correction_reason,
                        changed_by=admin.id,
                    )
                )
                changes.append(
                    {
                        "q": leaves[c.exam_question_id].number,
                        "old": str(old[0]) if old[0] is not None else None,
                        "new": str(c.awarded_marks) if c.awarded_marks is not None else None,
                        "not_attempted": c.not_attempted,
                        "reason": c.correction_reason,
                    }
                )
            await session.flush()
        except DBAPIError as exc:
            raise AppError(422, "VALIDATION_ERROR", db_message(exc)) from exc
        if not changes:
            return r.version
        totals = await _result_totals(session, r, exam)
        new_version = r.version + 1
        await session.execute(
            update(SubmissionResult)
            .where(SubmissionResult.id == r.id)
            .values(
                total=totals.overall,
                section_totals={str(s.section_id): str(s.total) for s in totals.sections},
                method=ResultMethod.admin_corrected,
                version=new_version,
                reviewed_by=admin.id,
            )
        )
        await write_audit(
            session,
            ctx,
            action="result.correct",
            entity_type="submission_result",
            entity_id=r.id,
            exam_id=exam.id,
            before={"total": str(r.total)},
            after={"total": str(totals.overall), "changes": changes},
        )
        return new_version


async def _approve(
    session: AsyncSession, admin: CurrentUser, r: SubmissionResult, ctx: AuditContext, bulk: bool
) -> None:
    sub, exam, es = await _context(session, r)
    if es is None or es.status is not SessionStatus.submitted:
        raise AppError(
            409, "INVALID_STATE", "Final approval requires a valuation submitted by the teacher"
        )
    now = datetime.now(UTC)
    try:
        await session.execute(
            update(SubmissionResult)
            .where(SubmissionResult.id == r.id)
            .values(
                status=ResultStatus.approved,
                approved_by=admin.id,
                approved_at=now,
                reviewed_by=admin.id,
                withheld_reason=None,
                version=r.version + 1,
            )
        )
    except DBAPIError as exc:
        raise AppError(409, "INVALID_STATE", db_message(exc)) from exc
    await session.execute(
        update(Submission).where(Submission.id == sub.id).values(status=SubmissionStatus.approved)
    )
    # Regenerate the evaluated PDF with the final marks.
    await enqueue_pdf(session, sub.id, admin.id)
    await write_audit(
        session,
        ctx,
        action="result.approve_bulk" if bulk else "result.approve",
        entity_type="submission_result",
        entity_id=r.id,
        exam_id=exam.id,
        before={"status": r.status.value},
        after={"status": "approved", "total": str(r.total)},
    )


async def approve(
    db: Database, admin: CurrentUser, result_id: uuid.UUID, if_match: int | None, ctx: AuditContext
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        r = await _result(session, result_id, lock=True)
        if r.status is ResultStatus.approved:
            raise AppError(409, "INVALID_STATE", "This result is already approved")
        if if_match is not None:
            _check_version(r, if_match)
        await _approve(session, admin, r, ctx, bulk=False)


async def withhold(
    db: Database, admin: CurrentUser, result_id: uuid.UUID, reason: str, ctx: AuditContext
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        r = await _result(session, result_id, lock=True)
        if r.status is not ResultStatus.pending_review:
            raise AppError(409, "INVALID_STATE", "Only a result under review can be withheld")
        _, exam, _ = await _context(session, r)
        await session.execute(
            update(SubmissionResult)
            .where(SubmissionResult.id == r.id)
            .values(
                status=ResultStatus.withheld,
                withheld_reason=reason,
                reviewed_by=admin.id,
                version=r.version + 1,
            )
        )
        await write_audit(
            session,
            ctx,
            action="result.withhold",
            entity_type="submission_result",
            entity_id=r.id,
            exam_id=exam.id,
            after={"status": "withheld", "reason": reason},
        )


async def reopen(
    db: Database, admin: CurrentUser, result_id: uuid.UUID, reason: str, ctx: AuditContext
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        r = await _result(session, result_id, lock=True)
        if r.status is ResultStatus.pending_review:
            raise AppError(409, "INVALID_STATE", "This result is already under review")
        sub, exam, _ = await _context(session, r)
        await session.execute(
            update(SubmissionResult)
            .where(SubmissionResult.id == r.id)
            .values(
                status=ResultStatus.pending_review,
                approved_by=None,
                approved_at=None,
                withheld_reason=None,
                version=r.version + 1,
            )
        )
        await session.execute(
            update(Submission)
            .where(Submission.id == sub.id)
            .values(status=SubmissionStatus.under_review)
        )
        await write_audit(
            session,
            ctx,
            action="result.reopen",
            entity_type="submission_result",
            entity_id=r.id,
            exam_id=exam.id,
            before={"status": r.status.value},
            after={"status": "pending_review", "reason": reason},
        )


async def approve_bulk(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, ctx: AuditContext
) -> BulkApproveOut:
    """Approve every pending result of the exam that has no corrections and a submitted
    valuation; everything else is left for individual review."""
    async with db.user_tx(admin.claims_json) as session:
        exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
        if exam is None:
            raise AppError(404, "NOT_FOUND", "Exam not found")
        pending = list(
            await session.scalars(
                select(SubmissionResult)
                .join(Submission, Submission.id == SubmissionResult.submission_id)
                .where(
                    Submission.exam_id == exam_id,
                    SubmissionResult.status == ResultStatus.pending_review,
                )
                .with_for_update(of=SubmissionResult)
            )
        )
        approved = skipped = 0
        for r in pending:
            corrected = await session.scalar(
                select(func.count()).where(
                    ResultQuestionMark.result_id == r.id,
                    ResultQuestionMark.source == MarkSource.admin_correction,
                )
            )
            es_status = await session.scalar(
                select(EvaluationSession.status).where(EvaluationSession.id == r.source_session_id)
            )
            if corrected or es_status is not SessionStatus.submitted:
                skipped += 1
                continue
            await _approve(session, admin, r, ctx, bulk=True)
            approved += 1
        return BulkApproveOut(approved=approved, skipped=skipped)
