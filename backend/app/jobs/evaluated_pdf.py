"""`generate_evaluated_pdf` job (docs/01 §5.5; ADR 0007).

Reads everything with the privileged connection (background work), renders in a thread, and
stores a NEW versioned object `evaluated-scripts/{exam_id}/{submission_id}/v{n}.pdf`. The
original in `answer-scripts` is only downloaded. Marks on the summary are the result's
(final marks once approved, including admin corrections); annotations are the submitted
valuation's.
"""

from __future__ import annotations

import asyncio
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import select, update

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.db.models import (
    Annotation,
    EvaluationSession,
    Exam,
    ExamQuestion,
    MarkSource,
    Profile,
    ResultQuestionMark,
    ResultStatus,
    SessionStatus,
    Submission,
    SubmissionResult,
)
from app.db.session import Database
from app.marks.engine import MarkValue, compute_totals
from app.pdf.evaluated import AnnotationIn, QuestionLine, SectionLine, Summary, render_evaluated_pdf
from app.services.workspace import _paper
from app.storage.client import ANSWER_SCRIPTS, EVALUATED_SCRIPTS, Storage

JOB_TYPE = "generate_evaluated_pdf"


class PermanentJobError(Exception):
    """The job can never succeed as requested; do not retry."""


def _fmt(value: Decimal | None) -> str:
    if value is None:
        return "—"
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return text or "0"


async def generate(
    db: Database, storage: Storage, settings: Settings, payload: dict[str, Any]
) -> dict[str, Any]:
    submission_id = uuid.UUID(str(payload["submission_id"]))
    async with db.system_tx() as session:
        sub = await session.scalar(select(Submission).where(Submission.id == submission_id))
        if sub is None or not sub.original_path:
            raise PermanentJobError("script not found or has no original file")
        exam = await session.scalar(select(Exam).where(Exam.id == sub.exam_id))
        result = await session.scalar(
            select(SubmissionResult).where(SubmissionResult.submission_id == sub.id)
        )
        if exam is None or result is None or result.source_session_id is None:
            raise PermanentJobError("no submitted valuation for this script")
        es = await session.scalar(
            select(EvaluationSession).where(EvaluationSession.id == result.source_session_id)
        )
        if es is None or es.status is not SessionStatus.submitted:
            raise PermanentJobError("the valuation is not submitted")
        teacher = await session.scalar(select(Profile).where(Profile.id == es.teacher_id))
        annotations = [
            AnnotationIn(a.page_number, a.type.value, dict(a.data), a.z_index)
            for a in await session.scalars(
                select(Annotation).where(
                    Annotation.session_id == es.id, Annotation.deleted_at.is_(None)
                )
            )
        ]
        defs, leaves = await _paper(session, exam.id)
        numbers = {
            q.id: q
            for q in await session.scalars(
                select(ExamQuestion).where(ExamQuestion.exam_id == exam.id)
            )
        }
        rmarks = {
            m.exam_question_id: m
            for m in await session.scalars(
                select(ResultQuestionMark).where(ResultQuestionMark.result_id == result.id)
            )
        }
        totals = compute_totals(
            defs,
            {k: MarkValue(m.awarded_marks, m.not_attempted) for k, m in rmarks.items()},
            exam.total_max_marks,
        )
        counted = {qid for s in totals.sections for qid in s.counted_question_ids}

        def top(qid: uuid.UUID) -> uuid.UUID:
            q = numbers[qid]
            while q.parent_id is not None:
                q = numbers[q.parent_id]
            return q.id

        questions = []
        for qid in leaves:
            m = rmarks.get(qid)
            awarded = "NA" if m and m.not_attempted else _fmt(m.awarded_marks if m else None)
            notes = []
            if m and m.source is MarkSource.admin_correction:
                notes.append("corrected")
            if top(qid) not in counted:
                notes.append("not counted")
            questions.append(
                QuestionLine(
                    numbers[qid].number, awarded, _fmt(numbers[qid].max_marks), ", ".join(notes)
                )
            )
        version = sub.evaluated_pdf_version + 1
        summary = Summary(
            register_number=sub.register_number,
            exam_title=exam.title,
            exam_code=exam.code,
            evaluator=teacher.full_name if teacher else "—",
            status="Final (approved)"
            if result.status is ResultStatus.approved
            else "Provisional (under review)",
            overall=_fmt(totals.overall),
            max_marks=_fmt(exam.total_max_marks),
            generated_at=datetime.now(UTC),
            version=version,
            sections=[SectionLine(s.label, _fmt(s.total), _fmt(s.max)) for s in totals.sections],
            questions=questions,
        )
        original_path, exam_id, old_version = sub.original_path, exam.id, sub.evaluated_pdf_version
        approved = result.status is ResultStatus.approved

    original = await storage.download(
        ANSWER_SCRIPTS, original_path, settings.upload_max_file_mb * 1024 * 1024
    )
    rendered = await asyncio.to_thread(render_evaluated_pdf, original, annotations, summary)
    path = f"{exam_id}/{submission_id}/v{version}.pdf"
    await storage.upload(EVALUATED_SCRIPTS, path, rendered, "application/pdf")

    async with db.system_tx() as session:
        updated = await session.execute(
            update(Submission)
            .where(Submission.id == submission_id, Submission.evaluated_pdf_version == old_version)
            .values(
                evaluated_pdf_path=path,
                evaluated_pdf_version=version,
                final_total=totals.overall if approved else None,
            )
        )
        if getattr(updated, "rowcount", 1) == 0:
            # Another run stored a newer version meanwhile; keep theirs (ours stays as v{n}).
            return {"path": path, "version": version, "superseded": True}
        await write_audit(
            session,
            AuditContext(),
            action="evaluated_pdf.generate",
            entity_type="submission",
            entity_id=submission_id,
            exam_id=exam_id,
            after={"path": path, "version": version, "bytes": len(rendered)},
        )
    return {"path": path, "version": version, "bytes": len(rendered)}
