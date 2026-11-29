"""AI suggestions: request, read, decide; AI settings and status (docs/03 §8; ADR 0008).

Authorization:
* Request: admins for any script of an AI-enabled exam; teachers only if the exam allows
  teachers to request AI and they hold a live assignment (also enforced by app.enqueue_job).
* Read: admins; teachers for scripts they hold (RLS).
* Decide (accept / modify / reject): the teacher holding the script, in their writable session.
  Accept and modify write the mark AS THE TEACHER through the normal validated mark write
  (`apply_marks`, source `ai_accepted` / `ai_modified`, linked to the suggestion), with
  `If-Match` on the session version. No other path turns a suggestion into a mark.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import func, select, update
from sqlalchemy.dialects.postgresql import distinct_on
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai import policy
from app.ai.circuit import CIRCUIT
from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    AIDecision,
    AIEvaluation,
    AIStatus,
    AppSetting,
    AssignmentStatus,
    EvaluationSession,
    Exam,
    ExamQuestion,
    Job,
    JobStatus,
    MarkingScheme,
    MarkSource,
    PaperAssignment,
    Submission,
    SubmissionStatus,
)
from app.db.session import Database
from app.jobs import queue
from app.jobs.ai_evaluate import JOB_TYPE, current_providers
from app.schemas.ai import (
    AIEvaluationOut,
    AISettings,
    AIStatusOut,
    BulkTriggerOut,
    HostedApproval,
    TriggerOut,
)
from app.schemas.workspace import MarkIn, MarksOut
from app.services.workspace import (
    _check_version,
    _exam_for,
    _lock,
    _require_writable,
    apply_marks,
)


def ai_configured(settings: Settings) -> bool:
    return current_providers(settings).available


def _not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "AI suggestion not found")


async def _sub_exam(session: AsyncSession, submission_id: uuid.UUID) -> tuple[Submission, Exam]:
    sub = await session.scalar(select(Submission).where(Submission.id == submission_id))
    exam = await session.scalar(select(Exam).where(Exam.id == sub.exam_id)) if sub else None
    if sub is None or exam is None:
        raise AppError(404, "NOT_FOUND", "Submission not found")
    return sub, exam


async def _require_ai(session: AsyncSession, settings: Settings, exam: Exam) -> None:
    if not exam.ai_enabled:
        raise AppError(409, "AI_DISABLED", "AI suggestions are not enabled for this exam")
    if not ai_configured(settings):
        raise AppError(503, "AI_UNAVAILABLE", "AI is not configured on this server")
    has_scheme = await session.scalar(
        select(func.count())
        .select_from(MarkingScheme)
        .join(ExamQuestion, ExamQuestion.id == MarkingScheme.exam_question_id)
        .where(ExamQuestion.exam_id == exam.id, MarkingScheme.is_active)
    )
    if not has_scheme:
        raise AppError(409, "NO_SCHEMES", "AI needs active marking schemes for the questions")


async def trigger(
    db: Database,
    settings: Settings,
    user: CurrentUser,
    submission_id: uuid.UUID,
    question_ids: list[uuid.UUID],
    ctx: AuditContext,
) -> TriggerOut:
    async with db.user_tx(user.claims_json) as session:
        sub, exam = await _sub_exam(session, submission_id)  # RLS: 404 for other teachers
        if not user.is_admin and not exam.teacher_can_trigger_ai:
            raise AppError(403, "FORBIDDEN", "Only administrators can request AI for this exam")
        await _require_ai(session, settings, exam)
        job_id = await queue.enqueue(
            session,
            JOB_TYPE,
            {"submission_id": str(sub.id), "question_ids": [str(q) for q in question_ids]},
            dedupe_key=f"ai:{sub.id}",
            created_by=user.id,
            max_attempts=4,
        )
        await write_audit(
            session,
            ctx,
            action="ai.trigger",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=exam.id,
            after={"questions": len(question_ids) or "all", "job_id": str(job_id)},
        )
        return TriggerOut(queued=job_id is not None, job_id=job_id)


async def trigger_bulk(
    db: Database, settings: Settings, admin: CurrentUser, exam_id: uuid.UUID, ctx: AuditContext
) -> BulkTriggerOut:
    async with db.user_tx(admin.claims_json) as session:
        exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
        if exam is None:
            raise AppError(404, "NOT_FOUND", "Exam not found")
        await _require_ai(session, settings, exam)
        subs = list(
            await session.scalars(
                select(Submission.id).where(
                    Submission.exam_id == exam_id,
                    Submission.status.in_(
                        [
                            SubmissionStatus.ready,
                            SubmissionStatus.assigned,
                            SubmissionStatus.in_evaluation,
                        ]
                    ),
                )
            )
        )
        queued = 0
        for sid in subs:
            if await queue.enqueue(
                session,
                JOB_TYPE,
                {"submission_id": str(sid), "question_ids": []},
                dedupe_key=f"ai:{sid}",
                created_by=admin.id,
                priority=150,
                max_attempts=4,
            ):
                queued += 1
        await write_audit(
            session,
            ctx,
            action="ai.trigger_bulk",
            entity_type="exam",
            entity_id=exam.id,
            exam_id=exam.id,
            after={"queued": queued, "scripts": len(subs)},
        )
        return BulkTriggerOut(queued=queued, skipped=len(subs) - queued)


async def latest(
    db: Database, user: CurrentUser, submission_id: uuid.UUID
) -> list[AIEvaluationOut]:
    async with db.user_tx(user.claims_json) as session:
        await _sub_exam(session, submission_id)
        rows = await session.scalars(
            select(AIEvaluation)
            .where(AIEvaluation.submission_id == submission_id)
            .order_by(AIEvaluation.exam_question_id, AIEvaluation.created_at.desc())
            .ext(distinct_on(AIEvaluation.exam_question_id))
        )
        return [AIEvaluationOut.model_validate(r) for r in rows]


async def get(db: Database, user: CurrentUser, ai_id: uuid.UUID) -> AIEvaluationOut:
    async with db.user_tx(user.claims_json) as session:
        row = await session.scalar(select(AIEvaluation).where(AIEvaluation.id == ai_id))
        if row is None:
            raise _not_found()
        return AIEvaluationOut.model_validate(row)


async def _teacher_session(
    session: AsyncSession, teacher: CurrentUser, submission_id: uuid.UUID
) -> EvaluationSession:
    es = await session.scalar(
        select(EvaluationSession)
        .join(PaperAssignment, PaperAssignment.id == EvaluationSession.assignment_id)
        .where(
            EvaluationSession.submission_id == submission_id,
            EvaluationSession.teacher_id == teacher.id,
            PaperAssignment.status != AssignmentStatus.revoked,
        )
    )
    if es is None:
        raise AppError(409, "INVALID_STATE", "Open the script in the workspace first")
    return es


async def decide(
    db: Database,
    teacher: CurrentUser,
    ai_id: uuid.UUID,
    decision: AIDecision,
    ctx: AuditContext,
    *,
    if_match: int | None = None,
    batch_id: uuid.UUID | None = None,
    awarded: Any = None,
    comment: str | None = None,
    reason: str | None = None,
) -> MarksOut | None:
    async with db.user_tx(teacher.claims_json) as session:
        row = await session.scalar(select(AIEvaluation).where(AIEvaluation.id == ai_id))
        if row is None:
            raise _not_found()
        if row.status is not AIStatus.completed:
            raise AppError(409, "INVALID_STATE", "Only a completed suggestion can be decided")
        if row.decision is not AIDecision.pending:
            raise AppError(409, "INVALID_STATE", "This suggestion was already decided")
        # Lock after the checks: FOR UPDATE only sees rows the decide policy admits.
        locked = await session.scalar(
            select(AIEvaluation.id).where(AIEvaluation.id == ai_id).with_for_update()
        )
        if locked is None:
            raise AppError(409, "INVALID_STATE", "This suggestion can no longer be decided")
        es = await _teacher_session(session, teacher, row.submission_id)
        await _require_writable(session, es)
        es = await _lock(session, es)
        exam, _ = await _exam_for(session, es)
        out: MarksOut | None = None
        if decision is not AIDecision.rejected:
            assert batch_id is not None
            if not _check_version(es, if_match, batch_id):
                raise AppError(409, "VERSION_CONFLICT", "Already applied; reload the script")
            value = row.suggested_marks if decision is AIDecision.accepted else awarded
            out = await apply_marks(
                session,
                teacher,
                es,
                exam,
                [
                    MarkIn(
                        exam_question_id=row.exam_question_id, awarded_marks=value, comment=comment
                    )
                ],
                batch_id,
                ctx,
                source=MarkSource.ai_accepted
                if decision is AIDecision.accepted
                else MarkSource.ai_modified,
                ai_evaluation_id=row.id,
                audit_action=f"ai.{decision.value}",
            )
        await session.execute(
            update(AIEvaluation)
            .where(AIEvaluation.id == row.id)
            .values(decision=decision, decided_by=teacher.id, decided_at=datetime.now(UTC))
        )
        if decision is AIDecision.rejected:
            await write_audit(
                session,
                ctx,
                action="ai.rejected",
                entity_type="ai_evaluation",
                entity_id=row.id,
                exam_id=exam.id,
                after={"reason": reason, "suggested": str(row.suggested_marks)},
            )
        return out


# ------------------------------------------------------------------------ settings / status


async def get_settings(session: AsyncSession) -> AISettings:
    allowed = await policy.allowed_providers(session)
    approval_row = await session.scalar(
        select(AppSetting).where(AppSetting.key == policy.APPROVAL_KEY)
    )
    approval = (
        HostedApproval.model_validate(approval_row.value)
        if approval_row and policy.approval_is_valid(approval_row.value)
        else None
    )
    return AISettings(
        allowed_providers=[p for p in allowed if p in ("ollama", "institution", "hosted")],
        hosted_approval=approval,
    )


async def put_settings(
    db: Database, admin: CurrentUser, body: AISettings, ctx: AuditContext
) -> AISettings:
    if "hosted" in body.allowed_providers and body.hosted_approval is None:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Allowing the hosted provider requires the institutional approval record",
        )
    async with db.user_tx(admin.claims_json) as session:
        before = await get_settings(session)
        for key, value in (
            (policy.ALLOWED_KEY, list(body.allowed_providers)),
            (
                policy.APPROVAL_KEY,
                body.hosted_approval.model_dump(mode="json") if body.hosted_approval else None,
            ),
        ):
            existing = await session.scalar(select(AppSetting).where(AppSetting.key == key))
            if existing is None:
                session.add(AppSetting(key=key, value=value, updated_by=admin.id))
            else:
                existing.value = value
                existing.updated_by = admin.id
        await session.flush()
        await write_audit(
            session,
            ctx,
            action="settings.ai",
            entity_type="app_settings",
            before=before.model_dump(mode="json"),
            after=body.model_dump(mode="json"),
        )
        return body


async def status(db: Database, settings: Settings, admin: CurrentUser) -> AIStatusOut:
    providers = current_providers(settings)
    async with db.user_tx(admin.claims_json) as session:
        current = await get_settings(session)
        queued = await session.scalar(
            select(func.count())
            .select_from(Job)
            .where(Job.type == JOB_TYPE, Job.status.in_([JobStatus.queued, JobStatus.running]))
        )
    reachable: bool | None = None
    if providers.text is not None and not CIRCUIT.is_open:
        reachable = await providers.text.ping()
    return AIStatusOut(
        provider=providers.name,
        configured=providers.available,
        allowed=providers.name in current.allowed_providers,
        reachable=reachable,
        circuit_open=CIRCUIT.is_open,
        queued_jobs=int(queued or 0),
        ocr=providers.ocr is not None,
        vision_model=getattr(providers.vision, "vision_model", None),
        text_model=getattr(providers.text, "model", None),
        hosted_approval_recorded=current.hosted_approval is not None,
        settings=current,
    )
