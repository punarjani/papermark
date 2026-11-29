"""Validate, submit and reopen a valuation (docs/01 §4.3, §5.3, §5.5a; ADR 0006).

* Validate is a dry run of submit: completeness problems and backend totals.
* Submit recomputes totals, refuses incomplete valuations, then calls `app.submit_session()`,
  which freezes the session, moves assignment / script / bundle status and creates (or, after a
  reopen, refreshes) the `pending_review` result from the teacher's marks.
* Reopen (admin, reason required) unfreezes a submitted valuation through
  `app.reopen_session()`. An approved result must be reopened first.
"""

from __future__ import annotations

import json
import uuid

from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import EvaluationSession, Exam, ExamQuestion, QuestionMark
from app.db.session import Database
from app.marks.engine import MarkValue, Totals, compute_totals, submission_problems
from app.schemas.results import SubmitOut, SubmitProblemOut, ValidateOut
from app.schemas.workspace import SessionOut
from app.services.jobs import enqueue_pdf
from app.services.workspace import (
    _exam_for,
    _lock,
    _paper,
    _require_writable,
    _session,
    _totals_out,
    not_found,
)


def db_message(exc: DBAPIError) -> str:
    """The text of a `raise exception` from a database function, without driver noise."""
    raw = str(getattr(exc, "orig", exc))
    for marker in ("ERROR:", "CheckViolationError:", "RaiseError:"):
        if marker in raw:
            raw = raw.split(marker, 1)[1]
    return raw.strip().splitlines()[0].strip(" :")


async def _evaluate(
    session: AsyncSession, es: EvaluationSession
) -> tuple[Exam, Totals, list[SubmitProblemOut]]:
    exam, _ = await _exam_for(session, es)
    defs, _ = await _paper(session, exam.id)
    numbers = {
        q.id: q.number
        for q in await session.scalars(select(ExamQuestion).where(ExamQuestion.exam_id == exam.id))
    }
    rows = list(
        await session.scalars(
            select(QuestionMark)
            .where(QuestionMark.session_id == es.id)
            .execution_options(populate_existing=True)
        )
    )
    values = {r.exam_question_id: MarkValue(r.awarded_marks, r.not_attempted) for r in rows}
    totals = compute_totals(defs, values, exam.total_max_marks)
    problems = [
        SubmitProblemOut(
            question_id=p.question_id,
            number=numbers.get(p.question_id, "?"),
            issue=p.issue,
            message=p.message,
        )
        for p in submission_problems(defs, values, numbers)
    ]
    return exam, totals, problems


async def validate_session(
    db: Database, teacher: CurrentUser, session_id: uuid.UUID
) -> ValidateOut:
    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        await _require_writable(session, es)
        _, totals, problems = await _evaluate(session, es)
        return ValidateOut(ok=not problems, problems=problems, totals=_totals_out(totals))


async def submit_session(
    db: Database,
    teacher: CurrentUser,
    session_id: uuid.UUID,
    if_match: int | None,
    ctx: AuditContext,
) -> SubmitOut:
    async with db.user_tx(teacher.claims_json) as session:
        es = await _session(session, teacher, session_id)
        await _require_writable(session, es)
        es = await _lock(session, es)
        if if_match is not None and if_match != es.version:
            raise AppError(
                409,
                "VERSION_CONFLICT",
                "This evaluation changed since it was loaded. Reload before submitting.",
                [{"field": "version", "issue": "stale", "message": str(es.version)}],
            )
        exam, totals, problems = await _evaluate(session, es)
        if problems:
            raise AppError(
                422,
                "SUBMIT_INCOMPLETE",
                f"{len(problems)} question(s) still need marks or 'not attempted'",
                [
                    {"field": str(p.question_id), "issue": p.issue, "message": p.message}
                    for p in problems
                ],
            )
        section_totals = {str(s.section_id): str(s.total) for s in totals.sections}
        try:
            result_id = await session.scalar(
                text(
                    "select app.submit_session(cast(:s as uuid), cast(:t as numeric), "
                    "cast(:st as jsonb))"
                ),
                {"s": str(es.id), "t": str(totals.overall), "st": json.dumps(section_totals)},
            )
        except DBAPIError as exc:
            msg = db_message(exc)
            if "session not found" in msg:
                raise not_found() from exc
            raise AppError(409, "INVALID_STATE", msg) from exc
        # The evaluated PDF is generated in the background (same transaction: queued only if
        # the submit commits).
        await enqueue_pdf(session, es.submission_id, teacher.id)
        await write_audit(
            session,
            ctx,
            action="session.submit",
            entity_type="evaluation_session",
            entity_id=es.id,
            exam_id=exam.id,
            after={"total": str(totals.overall), "result_id": str(result_id)},
        )
        await session.refresh(es)
        return SubmitOut(
            session=SessionOut.model_validate(es), result_id=result_id, totals=_totals_out(totals)
        )


async def reopen_session(
    db: Database, admin: CurrentUser, session_id: uuid.UUID, reason: str, ctx: AuditContext
) -> SessionOut:
    async with db.user_tx(admin.claims_json) as session:
        es = await _session(session, admin, session_id)
        before = es.status.value
        try:
            await session.execute(
                text("select app.reopen_session(cast(:s as uuid), :r)"),
                {"s": str(es.id), "r": reason},
            )
        except DBAPIError as exc:
            raise AppError(409, "INVALID_STATE", db_message(exc)) from exc
        exam, _ = await _exam_for(session, es)
        await write_audit(
            session,
            ctx,
            action="session.reopen",
            entity_type="evaluation_session",
            entity_id=es.id,
            exam_id=exam.id,
            before={"status": before},
            after={"status": "reopened", "reason": reason},
        )
        await session.refresh(es)
        return SessionOut.model_validate(es)
