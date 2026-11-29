"""Reports and analytics (docs/03 §10). Administrators only; read in the admin's RLS-scoped
transaction. Marks come from `submission_results` (final marks once approved, including
corrections), never recomputed differently from what is stored."""

from __future__ import annotations

import statistics
import uuid
from collections import defaultdict
from decimal import Decimal
from typing import Any

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    AIDecision,
    AIEvaluation,
    AIStatus,
    AssignmentStatus,
    EvaluationSession,
    Exam,
    ExamQuestion,
    ExamSection,
    MarkSource,
    PaperAssignment,
    Profile,
    QuestionMark,
    ResultQuestionMark,
    ResultStatus,
    SessionStatus,
    Submission,
    SubmissionResult,
)
from app.db.session import Database
from app.reports import analytics as an
from app.services.workspace import _paper


class QuestionReport(BaseModel):
    question_id: str
    number: str
    max_marks: Decimal
    answered: int
    not_attempted: int
    unmarked: int
    mean: Decimal | None
    median: Decimal | None
    stdev: Decimal | None
    mean_percent: Decimal | None
    full_marks: int
    zero_marks: int
    distribution: list[int]


class ExamSummary(BaseModel):
    exam_id: uuid.UUID
    title: str
    max_marks: Decimal
    pass_marks: Decimal | None
    results: int
    approved: int
    count: int
    mean: Decimal | None
    median: Decimal | None
    highest: Decimal | None
    lowest: Decimal | None
    pass_count: int | None
    pass_rate: Decimal | None
    distribution: list[int]  # 10 buckets of 10 % of the maximum
    sections: list[dict[str, Any]]


class TeacherReport(BaseModel):
    teacher_id: uuid.UUID
    teacher_name: str
    assigned: int
    in_progress: int
    submitted: int
    mean_minutes: Decimal | None
    median_minutes: Decimal | None
    mean_total: Decimal | None
    corrected_scripts: int
    corrections: int
    ai_accepted: int
    ai_modified: int
    ai_rejected: int


class AIQuestionAgreement(BaseModel):
    question_id: str
    number: str
    suggestions: int
    accepted: int
    modified: int
    rejected: int
    pending: int
    compared: int
    mean_abs_diff: Decimal | None
    exact_rate: Decimal | None


class AIAgreement(BaseModel):
    suggestions: int
    failed: int
    accepted: int
    modified: int
    rejected: int
    pending: int
    accept_rate: Decimal | None
    compared: int
    mean_abs_diff: Decimal | None
    exact_rate: Decimal | None
    within_step_rate: Decimal | None
    questions: list[AIQuestionAgreement]


async def _exam(session: AsyncSession, exam_id: uuid.UUID) -> Exam:
    exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
    if exam is None:
        raise AppError(404, "NOT_FOUND", "Exam not found")
    return exam


async def _columns(
    session: AsyncSession, exam: Exam
) -> tuple[list[an.QuestionCol], list[an.SectionCol], dict[uuid.UUID, ExamQuestion]]:
    _, leaves = await _paper(session, exam.id)
    all_q = {
        q.id: q
        for q in await session.scalars(select(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
    }

    def label(q: ExamQuestion) -> str:
        p = all_q.get(q.parent_id) if q.parent_id else None
        return q.number if p is None or q.number.startswith(p.number) else f"{p.number}{q.number}"

    questions = [an.QuestionCol(str(q.id), label(q), q.max_marks) for q in leaves.values()]
    sections = [
        an.SectionCol(str(s.id), s.label, s.max_marks)
        for s in await session.scalars(
            select(ExamSection)
            .where(ExamSection.exam_id == exam.id)
            .order_by(ExamSection.display_order)
        )
    ]
    return questions, sections, all_q


async def _student_rows(
    session: AsyncSession, exam: Exam, approved_only: bool
) -> list[an.StudentRow]:
    stmt = (
        select(SubmissionResult, Submission, Profile)
        .join(Submission, Submission.id == SubmissionResult.submission_id)
        .outerjoin(EvaluationSession, EvaluationSession.id == SubmissionResult.source_session_id)
        .outerjoin(Profile, Profile.id == EvaluationSession.teacher_id)
        .where(Submission.exam_id == exam.id)
    )
    if approved_only:
        stmt = stmt.where(SubmissionResult.status == ResultStatus.approved)
    results = list((await session.execute(stmt)).all())
    marks: dict[uuid.UUID, list[ResultQuestionMark]] = defaultdict(list)
    if results:
        for m in await session.scalars(
            select(ResultQuestionMark).where(
                ResultQuestionMark.result_id.in_([r.id for r, _, _ in results])
            )
        ):
            marks[m.result_id].append(m)
    rows = []
    for r, sub, teacher in results:
        rm = marks[r.id]
        rows.append(
            an.StudentRow(
                register_number=sub.register_number,
                student_name=sub.student_name,
                status=r.status.value,
                total=r.total,
                sections={k: Decimal(str(v)) for k, v in (r.section_totals or {}).items()},
                marks={str(m.exam_question_id): m.awarded_marks for m in rm},
                not_attempted={str(m.exam_question_id) for m in rm if m.not_attempted},
                teacher=teacher.full_name if teacher else None,
            )
        )
    return rows


async def marks_export(
    db: Database,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    fmt: str,
    approved_only: bool,
    ctx: AuditContext,
) -> tuple[bytes | dict[str, Any], str]:
    """Returns (content, file name); JSON returns a dict."""
    async with db.user_tx(admin.claims_json) as session:
        exam = await _exam(session, exam_id)
        questions, sections, _ = await _columns(session, exam)
        rows = await _student_rows(session, exam, approved_only)
        header, body = an.marks_table(questions, sections, rows)
        await write_audit(
            session,
            ctx,
            action="report.marks_export",
            entity_type="exam",
            entity_id=exam.id,
            exam_id=exam.id,
            after={"format": fmt, "rows": len(body), "approved_only": approved_only},
        )
        safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in exam.code)
        if fmt == "csv":
            return an.to_csv(header, body), f"{safe}-marks.csv"
        if fmt == "xlsx":
            scope = "approved results" if approved_only else "all results"
            title = f"{exam.title} ({exam.code}) — {scope}"
            return an.to_xlsx(title, header, body), f"{safe}-marks.xlsx"
        return {"header": header, "rows": body}, ""


async def question_analysis(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, approved_only: bool
) -> list[QuestionReport]:
    async with db.user_tx(admin.claims_json) as session:
        exam = await _exam(session, exam_id)
        questions, _, _ = await _columns(session, exam)
        rows = await _student_rows(session, exam, approved_only)
    out = []
    for q in questions:
        values = [r.marks.get(q.id) for r in rows if q.id not in r.not_attempted]
        na = sum(1 for r in rows if q.id in r.not_attempted)
        s = an.question_stats(q, values, na)
        out.append(QuestionReport(**s.__dict__))
    return out


async def summary(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID, approved_only: bool
) -> ExamSummary:
    async with db.user_tx(admin.claims_json) as session:
        exam = await _exam(session, exam_id)
        _, sections, _ = await _columns(session, exam)
        all_rows = await _student_rows(session, exam, False)
    rows = [r for r in all_rows if not approved_only or r.status == "approved"]
    totals = [r.total for r in rows]
    s = an.summarize(totals, exam.pass_marks)
    section_stats = []
    for sec in sections:
        vals = [r.sections.get(sec.id, Decimal(0)) for r in rows]
        section_stats.append(
            {
                "section_id": sec.id,
                "label": sec.label,
                "max": sec.max_marks,
                "mean": an.q2(Decimal(statistics.fmean(vals))) if vals else None,
            }
        )
    return ExamSummary(
        exam_id=exam.id,
        title=exam.title,
        max_marks=exam.total_max_marks,
        pass_marks=exam.pass_marks,
        results=len(all_rows),
        approved=sum(1 for r in all_rows if r.status == "approved"),
        distribution=an.total_distribution(totals, exam.total_max_marks),
        sections=section_stats,
        **s.__dict__,
    )


async def teacher_summary(
    db: Database, admin: CurrentUser, exam_id: uuid.UUID
) -> list[TeacherReport]:
    async with db.user_tx(admin.claims_json) as session:
        exam = await _exam(session, exam_id)
        assignments = list(
            (
                await session.execute(
                    select(PaperAssignment, Profile)
                    .join(Submission, Submission.id == PaperAssignment.submission_id)
                    .join(Profile, Profile.id == PaperAssignment.teacher_id)
                    .where(
                        Submission.exam_id == exam.id,
                        PaperAssignment.status != AssignmentStatus.revoked,
                    )
                )
            ).all()
        )
        sessions = {
            s.assignment_id: s
            for s in await session.scalars(
                select(EvaluationSession).where(
                    EvaluationSession.assignment_id.in_(
                        [a.id for a, _ in assignments] or [uuid.uuid4()]
                    )
                )
            )
        }
        session_ids = [s.id for s in sessions.values()]
        results = {
            r.source_session_id: r
            for r in await session.scalars(
                select(SubmissionResult).where(
                    SubmissionResult.source_session_id.in_(session_ids or [uuid.uuid4()])
                )
            )
        }
        corrections: dict[uuid.UUID, int] = defaultdict(int)
        for m in await session.scalars(
            select(ResultQuestionMark).where(
                ResultQuestionMark.result_id.in_(
                    [r.id for r in results.values()] or [uuid.uuid4()]
                ),
                ResultQuestionMark.source == MarkSource.admin_correction,
            )
        ):
            corrections[m.result_id] += 1
        ai_sources: dict[uuid.UUID, dict[str, int]] = defaultdict(lambda: defaultdict(int))
        for qm in await session.scalars(
            select(QuestionMark).where(
                QuestionMark.session_id.in_(session_ids or [uuid.uuid4()]),
                QuestionMark.source.in_([MarkSource.ai_accepted, MarkSource.ai_modified]),
            )
        ):
            ai_sources[qm.session_id][qm.source.value] += 1
        rejected: dict[uuid.UUID, int] = defaultdict(int)
        for ai in await session.scalars(
            select(AIEvaluation).where(
                AIEvaluation.decision == AIDecision.rejected,
                AIEvaluation.decided_by.is_not(None),
                AIEvaluation.submission_id.in_(
                    select(Submission.id).where(Submission.exam_id == exam.id)
                ),
            )
        ):
            if ai.decided_by:
                rejected[ai.decided_by] += 1

    per: dict[uuid.UUID, dict[str, Any]] = {}
    for a, teacher in assignments:
        t = per.setdefault(
            teacher.id,
            {
                "name": teacher.full_name,
                "assigned": 0,
                "in_progress": 0,
                "submitted": 0,
                "minutes": [],
                "totals": [],
                "corrected": 0,
                "corrections": 0,
                "acc": 0,
                "mod": 0,
            },
        )
        t["assigned"] += 1
        es = sessions.get(a.id)
        if es is None:
            continue
        if es.status is SessionStatus.submitted and es.submitted_at:
            t["submitted"] += 1
            t["minutes"].append(Decimal((es.submitted_at - es.started_at).total_seconds()) / 60)
            if es.computed_total is not None:
                t["totals"].append(es.computed_total)  # what the teacher gave (pre-correction)
            r = results.get(es.id)
            if r is not None:
                if corrections.get(r.id):
                    t["corrected"] += 1
                    t["corrections"] += corrections[r.id]
        else:
            t["in_progress"] += 1
        t["acc"] += ai_sources[es.id]["ai_accepted"]
        t["mod"] += ai_sources[es.id]["ai_modified"]
    out = []
    for tid, t in sorted(per.items(), key=lambda kv: kv[1]["name"]):
        mins = t["minutes"]
        out.append(
            TeacherReport(
                teacher_id=tid,
                teacher_name=t["name"],
                assigned=t["assigned"],
                in_progress=t["in_progress"],
                submitted=t["submitted"],
                mean_minutes=an.q2(Decimal(statistics.fmean(mins))) if mins else None,
                median_minutes=an.q2(Decimal(statistics.median(mins))) if mins else None,
                mean_total=an.q2(Decimal(statistics.fmean(t["totals"]))) if t["totals"] else None,
                corrected_scripts=t["corrected"],
                corrections=t["corrections"],
                ai_accepted=t["acc"],
                ai_modified=t["mod"],
                ai_rejected=rejected.get(tid, 0),
            )
        )
    return out


def _rate(n: int, d: int) -> Decimal | None:
    return an.q2(Decimal(n) / d * 100) if d else None


async def ai_agreement(db: Database, admin: CurrentUser, exam_id: uuid.UUID) -> AIAgreement:
    """AI suggestion vs FINAL mark (result marks), per question and overall."""
    async with db.user_tx(admin.claims_json) as session:
        exam = await _exam(session, exam_id)
        questions, _, _ = await _columns(session, exam)
        latest = list(
            await session.scalars(
                select(AIEvaluation)
                .join(Submission, Submission.id == AIEvaluation.submission_id)
                .where(Submission.exam_id == exam.id)
                .order_by(
                    AIEvaluation.submission_id,
                    AIEvaluation.exam_question_id,
                    AIEvaluation.created_at.desc(),
                )
                .ext(distinct_on(AIEvaluation.submission_id, AIEvaluation.exam_question_id))
            )
        )
        finals: dict[tuple[uuid.UUID, uuid.UUID], ResultQuestionMark] = {}
        for rm, sub_id in (
            await session.execute(
                select(ResultQuestionMark, SubmissionResult.submission_id)
                .join(SubmissionResult, SubmissionResult.id == ResultQuestionMark.result_id)
                .join(Submission, Submission.id == SubmissionResult.submission_id)
                .where(Submission.exam_id == exam.id)
            )
        ).all():
            finals[(sub_id, rm.exam_question_id)] = rm

    by_q: dict[str, dict[str, Any]] = {
        q.id: {"q": q, "n": 0, "acc": 0, "mod": 0, "rej": 0, "pend": 0, "diffs": []}
        for q in questions
    }
    failed = 0
    all_diffs: list[Decimal] = []
    for ai in latest:
        if ai.status is not AIStatus.completed:
            failed += ai.status is AIStatus.failed
            continue
        b = by_q.get(str(ai.exam_question_id))
        if b is None:
            continue
        b["n"] += 1
        key = {"accepted": "acc", "modified": "mod", "rejected": "rej", "pending": "pend"}[
            ai.decision.value
        ]
        b[key] += 1
        final = finals.get((ai.submission_id, ai.exam_question_id))
        if final is not None and ai.suggested_marks is not None:
            value = Decimal(0) if final.not_attempted else final.awarded_marks
            if value is not None:
                d = abs(ai.suggested_marks - value)
                b["diffs"].append(d)
                all_diffs.append(d)
    per_q = []
    for b in by_q.values():
        if not b["n"]:
            continue
        diffs = b["diffs"]
        per_q.append(
            AIQuestionAgreement(
                question_id=b["q"].id,
                number=b["q"].number,
                suggestions=b["n"],
                accepted=b["acc"],
                modified=b["mod"],
                rejected=b["rej"],
                pending=b["pend"],
                compared=len(diffs),
                mean_abs_diff=an.q2(sum(diffs, Decimal(0)) / len(diffs)) if diffs else None,
                exact_rate=_rate(sum(1 for d in diffs if d == 0), len(diffs)),
            )
        )
    n = sum(x.suggestions for x in per_q)
    acc = sum(x.accepted for x in per_q)
    decided = n - sum(x.pending for x in per_q)
    return AIAgreement(
        suggestions=n,
        failed=failed,
        accepted=acc,
        modified=sum(x.modified for x in per_q),
        rejected=sum(x.rejected for x in per_q),
        pending=sum(x.pending for x in per_q),
        accept_rate=_rate(acc, decided),
        compared=len(all_diffs),
        mean_abs_diff=an.q2(sum(all_diffs, Decimal(0)) / len(all_diffs)) if all_diffs else None,
        exact_rate=_rate(sum(1 for d in all_diffs if d == 0), len(all_diffs)),
        within_step_rate=_rate(sum(1 for d in all_diffs if d <= exam.marks_step), len(all_diffs)),
        questions=per_q,
    )
