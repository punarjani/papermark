"""Evaluation workspace: sessions, annotations and marks (docs/01 §3.1, §5.3; docs/03 §7).

Authorization (three layers, docs/06 §3):
1. Routes: teachers write, admins read.
2. Here: a session is resolved through the caller's RLS-scoped transaction; a teacher only
   reaches sessions of their own live assignments (others are 404), and writes require the
   session to be open.
3. Postgres: RLS on sessions/marks/annotations, triggers for frozen sessions, mark ranges and
   ownership; `app.open_session()` is the only path that changes assignment/script status.

Concurrency: every annotation or mark batch carries `If-Match: <version>` and a client
`batch_id`. A stale version is a 409 VERSION_CONFLICT — unless the batch is the last one
applied (a retry after a lost response), which is answered with the current version.
Client-supplied totals, owners and versions are never trusted: totals are recomputed here.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, text, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    Annotation,
    AssignmentStatus,
    EvaluationSession,
    Exam,
    ExamQuestion,
    ExamSection,
    MarkSource,
    PaperAssignment,
    QuestionMark,
    QuestionMarkHistory,
    SessionStatus,
    Submission,
    SubmissionPage,
)
from app.db.session import Database
from app.marks.engine import MarkValue, QuestionDef, SectionDef, Totals, compute_totals
from app.schemas.submissions import PageOut
from app.schemas.workspace import (
    AnnotationOut,
    BatchResult,
    MarkIn,
    MarkOut,
    MarksBatch,
    MarksOut,
    SectionTotalOut,
    SessionBundle,
    SessionOut,
    TotalsOut,
)
from app.services.exam_structure import get_structure
from app.storage.client import ANSWER_SCRIPTS, Storage
from app.workspace.annotations import AnnotationBatch


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Evaluation session not found")


# --------------------------------------------------------------------------- helpers


async def _session(
    session: AsyncSession, user: CurrentUser, session_id: uuid.UUID
) -> EvaluationSession:
    es = await session.scalar(  # RLS: teachers see only their live sessions
        select(EvaluationSession).where(EvaluationSession.id == session_id)
    )
    if es is None or (not user.is_admin and es.teacher_id != user.id):
        raise not_found()
    return es


async def _lock(session: AsyncSession, es: EvaluationSession) -> EvaluationSession:
    """Row lock for a write. Call after `_require_writable`: FOR UPDATE is filtered by the
    update policy, which only admits writable sessions."""
    locked = await session.scalar(
        select(EvaluationSession)
        .where(EvaluationSession.id == es.id)
        .with_for_update()
        .execution_options(populate_existing=True)
    )
    if locked is None:
        raise not_found()
    return locked


async def _require_writable(session: AsyncSession, es: EvaluationSession) -> None:
    if es.status is SessionStatus.submitted:
        raise AppError(409, "INVALID_STATE", "This evaluation has been submitted and is read-only")
    status = await session.scalar(
        select(PaperAssignment.status).where(PaperAssignment.id == es.assignment_id)
    )
    if status is AssignmentStatus.revoked:
        raise not_found()


def _check_version(es: EvaluationSession, if_match: int | None, batch_id: uuid.UUID) -> bool:
    """True if the batch must be applied; False if it is an already-applied retry."""
    if if_match is None:
        raise AppError(428, "PRECONDITION_REQUIRED", "Send the session version in If-Match")
    if if_match == es.version:
        return True
    if es.last_batch_id == batch_id:
        return False
    raise AppError(
        409,
        "VERSION_CONFLICT",
        "This evaluation was saved from another window or device. Reload to continue.",
        [{"field": "version", "issue": "stale", "message": str(es.version)}],
    )


async def _bump(
    session: AsyncSession, es: EvaluationSession, batch_id: uuid.UUID, **extra: Any
) -> int:
    new_version = es.version + 1
    await session.execute(
        update(EvaluationSession)
        .where(EvaluationSession.id == es.id)
        .values(
            version=new_version, last_batch_id=batch_id, last_saved_at=datetime.now(UTC), **extra
        )
    )
    return new_version


async def _paper(
    session: AsyncSession, exam_id: uuid.UUID
) -> tuple[list[SectionDef], dict[uuid.UUID, ExamQuestion]]:
    sections = list(
        await session.scalars(
            select(ExamSection)
            .where(ExamSection.exam_id == exam_id)
            .order_by(ExamSection.display_order)
        )
    )
    questions = list(
        await session.scalars(
            select(ExamQuestion)
            .where(ExamQuestion.exam_id == exam_id)
            .order_by(ExamQuestion.display_order)
        )
    )
    children: dict[uuid.UUID | None, list[ExamQuestion]] = {}
    for q in questions:
        children.setdefault(q.parent_id, []).append(q)

    def build(q: ExamQuestion) -> QuestionDef:
        return QuestionDef(
            q.id, q.max_marks, q.is_optional, tuple(build(c) for c in children.get(q.id, []))
        )

    defs = [
        SectionDef(
            id=s.id,
            label=s.label,
            max_marks=s.max_marks,
            questions=tuple(build(q) for q in children.get(None, []) if q.section_id == s.id),
            required_answers=s.required_answers,
            choice_rule=s.choice_rule.value,
        )
        for s in sections
    ]
    leaves = {q.id: q for q in questions if q.id not in children}
    return defs, leaves


async def _exam_for(session: AsyncSession, es: EvaluationSession) -> tuple[Exam, Submission]:
    sub = await session.scalar(select(Submission).where(Submission.id == es.submission_id))
    exam = await session.scalar(select(Exam).where(Exam.id == sub.exam_id)) if sub else None
    if sub is None or exam is None:
        raise not_found()
    return exam, sub


def _totals_out(t: Totals) -> TotalsOut:
    return TotalsOut(
        sections=[
            SectionTotalOut(
                section_id=s.section_id,
                label=s.label,
                total=s.total,
                max=s.max,
                counted_question_ids=s.counted_question_ids,
            )
            for s in t.sections
        ],
        overall=t.overall,
        max=t.max,
    )


async def _marks_out(session: AsyncSession, es: EvaluationSession, exam: Exam) -> MarksOut:
    defs, _ = await _paper(session, exam.id)
    rows = list(
        await session.scalars(
            select(QuestionMark)
            .where(QuestionMark.session_id == es.id)
            .execution_options(populate_existing=True)
        )
    )
    values = {m.exam_question_id: MarkValue(m.awarded_marks, m.not_attempted) for m in rows}
    totals = compute_totals(defs, values, exam.total_max_marks)
    return MarksOut(
        session_id=es.id,
        version=es.version,
        marks=[
            MarkOut(
                exam_question_id=m.exam_question_id,
                awarded_marks=m.awarded_marks,
                not_attempted=m.not_attempted,
                comment=m.comment,
                source=m.source,
                updated_at=m.updated_at,
            )
            for m in rows
        ],
        totals=_totals_out(totals),
        unmarked_question_ids=totals.unmarked_question_ids,
    )


# ---------------------------------------------------------------------------- open


async def open_session(
    db: Database,
    storage: Storage,
    settings: Settings,
    teacher: CurrentUser,
    assignment_id: uuid.UUID,
    ctx: AuditContext,
) -> SessionBundle:
    async with db.user_tx(teacher.claims_json) as session:
        existed = await session.scalar(
            select(EvaluationSession.id).where(EvaluationSession.assignment_id == assignment_id)
        )
        try:
            session_id = await session.scalar(
                text("select app.open_session(cast(:a as uuid))"), {"a": str(assignment_id)}
            )
        except DBAPIError as exc:
            if "assignment not found" in str(exc):
                raise AppError(404, "NOT_FOUND", "Assignment not found") from exc
            raise
        if existed is None:
            exam_id = await session.scalar(
                select(Submission.exam_id)
                .join(PaperAssignment, PaperAssignment.submission_id == Submission.id)
                .where(PaperAssignment.id == assignment_id)
            )
            await write_audit(
                session,
                ctx,
                action="session.open",
                entity_type="evaluation_session",
                entity_id=session_id,
                exam_id=exam_id,
                after={"assignment_id": str(assignment_id)},
            )

    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        exam, sub = await _exam_for(session, es)
        if not sub.original_path:
            raise AppError(409, "INVALID_STATE", "The script file is not available")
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
        pages = list(
            await session.scalars(
                select(SubmissionPage)
                .where(SubmissionPage.submission_id == sub.id)
                .order_by(SubmissionPage.page_number)
            )
        )
        annotations = list(
            await session.scalars(
                select(Annotation)
                .where(Annotation.session_id == es.id, Annotation.deleted_at.is_(None))
                .order_by(Annotation.page_number, Annotation.z_index)
            )
        )
        marks = await _marks_out(session, es, exam)
        writable = es.status is not SessionStatus.submitted

    structure = await get_structure(db, teacher, exam.id)
    from app.jobs.ai_evaluate import current_providers

    ai_on = exam.ai_enabled and current_providers(settings).available
    return SessionBundle(
        session=SessionOut.model_validate(es),
        file_url=file_url,
        file_url_expires_in=settings.signed_download_seconds,
        register_number=sub.register_number,
        exam_id=exam.id,
        exam_title=exam.title,
        marks_step=exam.marks_step,
        pages=[PageOut.model_validate(p) for p in pages],
        structure=structure,
        marks=marks,
        annotations=[AnnotationOut.model_validate(a) for a in annotations],
        read_only=not writable,
        ai_enabled=ai_on,
        ai_can_request=ai_on and exam.teacher_can_trigger_ai and writable,
    )


async def get_session(db: Database, user: CurrentUser, session_id: uuid.UUID) -> SessionOut:
    async with db.user_tx(user.claims_json) as session:
        return SessionOut.model_validate(await _session(session, user, session_id))


async def set_last_page(
    db: Database, teacher: CurrentUser, session_id: uuid.UUID, page: int
) -> SessionOut:
    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        _, sub = await _exam_for(session, es)
        if sub.page_count and page > sub.page_count:
            raise AppError(422, "VALIDATION_ERROR", f"The script has {sub.page_count} pages")
        if es.status is not SessionStatus.submitted:
            es = await _lock(session, es)
            await session.execute(
                update(EvaluationSession)
                .where(EvaluationSession.id == es.id)
                .values(last_page=page)
            )
            await session.refresh(es)
        return SessionOut.model_validate(es)


# ----------------------------------------------------------------------- annotations


async def list_annotations(
    db: Database, user: CurrentUser, session_id: uuid.UUID, page: int | None
) -> list[AnnotationOut]:
    async with db.user_tx(user.claims_json) as session:
        es = await _session(session, user, session_id)
        stmt = select(Annotation).where(
            Annotation.session_id == es.id, Annotation.deleted_at.is_(None)
        )
        if page is not None:
            stmt = stmt.where(Annotation.page_number == page)
        rows = await session.scalars(stmt.order_by(Annotation.page_number, Annotation.z_index))
        return [AnnotationOut.model_validate(a) for a in rows]


async def apply_annotation_batch(
    db: Database,
    teacher: CurrentUser,
    session_id: uuid.UUID,
    batch: AnnotationBatch,
    if_match: int | None,
) -> BatchResult:
    upsert_ids = [a.id for a in batch.upserts]
    if len(upsert_ids) != len(set(upsert_ids)):
        raise AppError(422, "VALIDATION_ERROR", "An annotation appears twice in one batch")
    if set(upsert_ids) & set(batch.deletes):
        raise AppError(
            422, "VALIDATION_ERROR", "An annotation cannot be saved and deleted together"
        )

    # Client-generated ids must not collide with another session's annotations.
    if upsert_ids:
        async with db.system_tx() as sys:
            foreign = await sys.scalar(
                select(Annotation.id)
                .where(Annotation.id.in_(upsert_ids), Annotation.session_id != session_id)
                .limit(1)
            )
        if foreign is not None:
            raise AppError(409, "CONFLICT", "Annotation id already in use")

    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        await _require_writable(session, es)
        es = await _lock(session, es)
        if not _check_version(es, if_match, batch.batch_id):
            return BatchResult(version=es.version, applied=0)
        _, sub = await _exam_for(session, es)
        too_far = [a.page_number for a in batch.upserts if a.page_number > (sub.page_count or 0)]
        if too_far:
            raise AppError(
                422, "VALIDATION_ERROR", f"Page {too_far[0]} does not exist in this script"
            )

        if batch.upserts:
            stmt = pg_insert(Annotation).values(
                [
                    {
                        "id": a.id,
                        "session_id": es.id,
                        "page_number": a.page_number,
                        "type": a.type,
                        "data": a.data.model_dump(mode="json"),
                        "z_index": a.z_index,
                        "deleted_at": None,
                    }
                    for a in batch.upserts
                ]
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=[Annotation.id],
                set_={
                    "page_number": stmt.excluded.page_number,
                    "type": stmt.excluded.type,
                    "data": stmt.excluded.data,
                    "z_index": stmt.excluded.z_index,
                    "deleted_at": None,
                },
                where=Annotation.session_id == es.id,
            )
            await session.execute(stmt)
        if batch.deletes:
            await session.execute(
                update(Annotation)
                .where(
                    Annotation.id.in_(batch.deletes),
                    Annotation.session_id == es.id,
                    Annotation.deleted_at.is_(None),
                )
                .values(deleted_at=datetime.now(UTC))
            )
        version = await _bump(session, es, batch.batch_id)
        return BatchResult(version=version, applied=batch.total_ops())


# ----------------------------------------------------------------------------- marks


async def get_marks(db: Database, user: CurrentUser, session_id: uuid.UUID) -> MarksOut:
    async with db.user_tx(user.claims_json) as session:
        es = await _session(session, user, session_id)
        exam, _ = await _exam_for(session, es)
        return await _marks_out(session, es, exam)


def _validate_marks(
    batch: MarksBatch, leaves: dict[uuid.UUID, ExamQuestion], step: Decimal
) -> None:
    problems: list[dict[str, Any]] = []
    seen: set[uuid.UUID] = set()
    for i, m in enumerate(batch.marks):
        field = f"marks[{i}]"
        q = leaves.get(m.exam_question_id)
        if m.exam_question_id in seen:
            problems.append({"field": field, "issue": "duplicate", "message": "Question repeated"})
        seen.add(m.exam_question_id)
        if q is None:
            problems.append(
                {
                    "field": field,
                    "issue": "unknown_question",
                    "message": "Marks are entered on questions without sub-questions of this exam",
                }
            )
            continue
        if m.awarded_marks is not None:
            if m.awarded_marks > q.max_marks:
                problems.append(
                    {
                        "field": field,
                        "issue": "above_max",
                        "message": f"Question {q.number}: {m.awarded_marks} exceeds "
                        f"the maximum {q.max_marks}",
                    }
                )
            elif m.awarded_marks % step != 0:
                problems.append(
                    {
                        "field": field,
                        "issue": "step",
                        "message": f"Question {q.number}: use multiples of {step}",
                    }
                )
    if problems:
        raise AppError(422, "VALIDATION_ERROR", str(problems[0]["message"]), problems)


async def apply_marks(
    session: AsyncSession,
    actor: CurrentUser,
    es: EvaluationSession,
    exam: Exam,
    marks: list[MarkIn],
    batch_id: uuid.UUID,
    ctx: AuditContext,
    *,
    source: MarkSource = MarkSource.manual,
    ai_evaluation_id: uuid.UUID | None = None,
    audit_action: str = "marks.update",
) -> MarksOut:
    """Validate and write marks in a locked, writable session; history, totals, version, audit.

    Shared by manual saving and by accepting/modifying an AI suggestion (which writes the mark
    as the teacher, with the AI source and a link to the suggestion).
    """
    defs, leaves = await _paper(session, exam.id)
    _validate_marks(MarksBatch(batch_id=batch_id, marks=marks), leaves, exam.marks_step)

    existing = {
        m.exam_question_id: m
        for m in await session.scalars(
            select(QuestionMark)
            .where(QuestionMark.session_id == es.id)
            .execution_options(populate_existing=True)
        )
    }
    changes: list[dict[str, Any]] = []
    for m in marks:
        before = existing.get(m.exam_question_id)
        comment = (m.comment or "").strip() or None
        if (
            source is MarkSource.manual
            and before is not None
            and (before.awarded_marks, before.not_attempted, before.comment)
            == (m.awarded_marks, m.not_attempted, comment)
        ):
            continue
        values = {
            "awarded_marks": m.awarded_marks,
            "not_attempted": m.not_attempted,
            "comment": comment,
            "source": source,
            "ai_evaluation_id": ai_evaluation_id,
            "updated_by": actor.id,
        }
        upsert = (
            pg_insert(QuestionMark)
            .values(session_id=es.id, exam_question_id=m.exam_question_id, **values)
            .on_conflict_do_update(constraint="question_marks_session_question_key", set_=values)
            .returning(QuestionMark.id)
        )
        mark_id = await session.scalar(upsert)
        old_awarded = before.awarded_marks if before else None
        old_na = before.not_attempted if before else None
        if (old_awarded, old_na) != (m.awarded_marks, m.not_attempted) or source is not (
            MarkSource.manual
        ):
            session.add(
                QuestionMarkHistory(
                    question_mark_id=mark_id,
                    session_id=es.id,
                    exam_question_id=m.exam_question_id,
                    old_awarded=old_awarded,
                    new_awarded=m.awarded_marks,
                    old_not_attempted=old_na,
                    new_not_attempted=m.not_attempted,
                    source=source,
                    changed_by=actor.id,
                )
            )
        changes.append(
            {
                "q": leaves[m.exam_question_id].number,
                "old": str(old_awarded) if old_awarded is not None else None,
                "new": str(m.awarded_marks) if m.awarded_marks is not None else None,
                "not_attempted": m.not_attempted,
            }
        )
    await session.flush()

    rows = list(
        await session.scalars(
            select(QuestionMark)
            .where(QuestionMark.session_id == es.id)
            .execution_options(populate_existing=True)
        )
    )
    totals = compute_totals(
        defs,
        {r.exam_question_id: MarkValue(r.awarded_marks, r.not_attempted) for r in rows},
        exam.total_max_marks,
    )
    await _bump(
        session,
        es,
        batch_id,
        computed_total=totals.overall,
        section_totals={str(s.section_id): str(s.total) for s in totals.sections},
    )
    if changes:
        after: dict[str, Any] = {"changes": changes, "total": str(totals.overall)}
        if ai_evaluation_id:
            after["ai_evaluation_id"] = str(ai_evaluation_id)
        await write_audit(
            session,
            ctx,
            action=audit_action,
            entity_type="evaluation_session",
            entity_id=es.id,
            exam_id=exam.id,
            after=after,
        )
    await session.refresh(es)
    return await _marks_out(session, es, exam)


async def save_marks(
    db: Database,
    teacher: CurrentUser,
    session_id: uuid.UUID,
    batch: MarksBatch,
    if_match: int | None,
    ctx: AuditContext,
) -> MarksOut:
    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        await _require_writable(session, es)
        es = await _lock(session, es)
        exam, _ = await _exam_for(session, es)
        if not _check_version(es, if_match, batch.batch_id):
            return await _marks_out(session, es, exam)
        return await apply_marks(session, teacher, es, exam, batch.marks, batch.batch_id, ctx)


async def history(
    db: Database, user: CurrentUser, session_id: uuid.UUID
) -> list[QuestionMarkHistory]:
    async with db.user_tx(user.claims_json) as session:
        es = await _session(session, user, session_id)
        rows = await session.scalars(
            select(QuestionMarkHistory)
            .where(QuestionMarkHistory.session_id == es.id)
            .order_by(QuestionMarkHistory.changed_at)
        )
        return list(rows)
