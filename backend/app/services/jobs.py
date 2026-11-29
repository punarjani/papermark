"""Jobs and evaluated-PDF downloads (docs/03 §9; ADR 0007). Administrators only."""

from __future__ import annotations

import os
import tempfile
import uuid
import zipfile
from datetime import UTC, datetime
from typing import Any

from pydantic import BaseModel, ConfigDict
from sqlalchemy import select, update

from app.audit import AuditContext, write_audit
from app.config import Settings
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import (
    EvaluationSession,
    Exam,
    Job,
    JobStatus,
    ResultStatus,
    SessionStatus,
    Submission,
    SubmissionResult,
)
from app.db.session import Database
from app.jobs import queue
from app.jobs.evaluated_pdf import JOB_TYPE as PDF_JOB
from app.storage.client import EVALUATED_SCRIPTS, Storage

MAX_ZIP_BYTES = 500 * 1024 * 1024


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    type: str
    payload: dict[str, Any]
    status: JobStatus
    attempts: int
    max_attempts: int
    run_after: datetime
    last_error: str | None
    result: dict[str, Any] | None
    created_by: uuid.UUID | None
    created_at: datetime
    started_at: datetime | None
    finished_at: datetime | None


async def enqueue_pdf(session: Any, submission_id: uuid.UUID, by: uuid.UUID | None) -> None:
    """Queue (re)generation of the evaluated PDF in the caller's transaction."""
    await queue.enqueue(
        session,
        PDF_JOB,
        {"submission_id": str(submission_id)},
        dedupe_key=f"pdf:{submission_id}",
        created_by=by,
    )


async def list_jobs(
    db: Database, admin: CurrentUser, type_: str | None, status: JobStatus | None, limit: int
) -> list[JobOut]:
    async with db.user_tx(admin.claims_json) as session:
        stmt = select(Job).order_by(Job.created_at.desc()).limit(limit)
        if type_:
            stmt = stmt.where(Job.type == type_)
        if status:
            stmt = stmt.where(Job.status == status)
        return [JobOut.model_validate(j) for j in await session.scalars(stmt)]


async def get_job(db: Database, admin: CurrentUser, job_id: uuid.UUID) -> JobOut:
    async with db.user_tx(admin.claims_json) as session:
        job = await session.scalar(select(Job).where(Job.id == job_id))
        if job is None:
            raise AppError(404, "NOT_FOUND", "Job not found")
        return JobOut.model_validate(job)


async def _transition(
    db: Database,
    admin: CurrentUser,
    job_id: uuid.UUID,
    allowed: tuple[JobStatus, ...],
    values: dict[str, Any],
    action: str,
    ctx: AuditContext,
) -> JobOut:
    await get_job(db, admin, job_id)  # admin can see it (404 otherwise)
    async with db.system_tx() as session:
        job = await session.scalar(select(Job).where(Job.id == job_id).with_for_update())
        if job is None:
            raise AppError(404, "NOT_FOUND", "Job not found")
        if job.status not in allowed:
            raise AppError(409, "INVALID_STATE", f"A {job.status.value} job cannot be {action}")
        await session.execute(update(Job).where(Job.id == job_id).values(**values))
        await write_audit(
            session,
            ctx,
            action=f"job.{action}",
            entity_type="job",
            entity_id=job_id,
            before={"status": job.status.value},
            after={"status": str(values["status"])},
            actor_id=admin.id,
        )
    return await get_job(db, admin, job_id)


async def retry(db: Database, admin: CurrentUser, job_id: uuid.UUID, ctx: AuditContext) -> JobOut:
    return await _transition(
        db,
        admin,
        job_id,
        (JobStatus.failed, JobStatus.cancelled),
        {
            "status": JobStatus.queued,
            "attempts": 0,
            "run_after": datetime.now(UTC),
            "finished_at": None,
        },
        "retried",
        ctx,
    )


async def cancel(db: Database, admin: CurrentUser, job_id: uuid.UUID, ctx: AuditContext) -> JobOut:
    return await _transition(
        db,
        admin,
        job_id,
        (JobStatus.queued,),
        {"status": JobStatus.cancelled, "finished_at": datetime.now(UTC)},
        "cancelled",
        ctx,
    )


async def regenerate(
    db: Database, admin: CurrentUser, submission_id: uuid.UUID, ctx: AuditContext
) -> None:
    async with db.user_tx(admin.claims_json) as session:
        row = (
            await session.execute(
                select(Submission, EvaluationSession)
                .join(SubmissionResult, SubmissionResult.submission_id == Submission.id)
                .join(EvaluationSession, EvaluationSession.id == SubmissionResult.source_session_id)
                .where(Submission.id == submission_id)
            )
        ).first()
        if row is None:
            raise AppError(404, "NOT_FOUND", "No evaluated script for this submission")
        sub, es = row
        if es.status is not SessionStatus.submitted:
            raise AppError(409, "INVALID_STATE", "The valuation is not submitted")
        await enqueue_pdf(session, sub.id, admin.id)
        await write_audit(
            session,
            ctx,
            action="evaluated_pdf.regenerate",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=sub.exam_id,
        )


async def evaluated_pdf_url(
    db: Database,
    storage: Storage,
    settings: Settings,
    admin: CurrentUser,
    submission_id: uuid.UUID,
    ctx: AuditContext,
) -> dict[str, Any]:
    async with db.user_tx(admin.claims_json) as session:
        sub = await session.scalar(select(Submission).where(Submission.id == submission_id))
        if sub is None:
            raise AppError(404, "NOT_FOUND", "Submission not found")
        if not sub.evaluated_pdf_path:
            raise AppError(404, "NOT_FOUND", "The evaluated PDF has not been generated yet")
        url = await storage.signed_download_url(
            EVALUATED_SCRIPTS, sub.evaluated_pdf_path, settings.signed_download_seconds
        )
        await write_audit(
            session,
            ctx,
            action="evaluated_pdf.download_url",
            entity_type="submission",
            entity_id=sub.id,
            exam_id=sub.exam_id,
            after={"version": sub.evaluated_pdf_version},
        )
        return {
            "url": url,
            "expires_in": settings.signed_download_seconds,
            "version": sub.evaluated_pdf_version,
        }


async def export_zip(
    db: Database,
    storage: Storage,
    admin: CurrentUser,
    exam_id: uuid.UUID,
    approved_only: bool,
    ctx: AuditContext,
) -> tuple[str, str]:
    """Builds a ZIP of the latest evaluated PDFs in a temporary file; returns (path, name)."""
    async with db.user_tx(admin.claims_json) as session:
        exam = await session.scalar(select(Exam).where(Exam.id == exam_id))
        if exam is None:
            raise AppError(404, "NOT_FOUND", "Exam not found")
        stmt = (
            select(Submission)
            .join(SubmissionResult, SubmissionResult.submission_id == Submission.id)
            .where(Submission.exam_id == exam_id, Submission.evaluated_pdf_path.is_not(None))
            .order_by(Submission.register_number)
        )
        if approved_only:
            stmt = stmt.where(SubmissionResult.status == ResultStatus.approved)
        subs = list(await session.scalars(stmt))
        if not subs:
            raise AppError(404, "NOT_FOUND", "No evaluated PDFs to export")
        await write_audit(
            session,
            ctx,
            action="evaluated_pdf.export_zip",
            entity_type="exam",
            entity_id=exam.id,
            exam_id=exam.id,
            after={"count": len(subs), "approved_only": approved_only},
        )
        code = exam.code
    tmp = tempfile.NamedTemporaryFile(prefix="papermark-", suffix=".zip", delete=False)
    total = 0
    try:
        with zipfile.ZipFile(tmp, "w", compression=zipfile.ZIP_STORED) as zf:
            for sub in subs:
                if not sub.evaluated_pdf_path:
                    continue
                data = await storage.download(
                    EVALUATED_SCRIPTS, sub.evaluated_pdf_path, MAX_ZIP_BYTES
                )
                total += len(data)
                if total > MAX_ZIP_BYTES:
                    raise AppError(
                        413, "PAYLOAD_TOO_LARGE", "Export larger than 500 MB; approved only?"
                    )
                safe = "".join(c if c.isalnum() or c in "-_" else "_" for c in sub.register_number)
                zf.writestr(f"{safe}.pdf", data)
        tmp.close()
    except BaseException:
        tmp.close()
        os.unlink(tmp.name)
        raise
    safe_code = "".join(c if c.isalnum() or c in "-_" else "_" for c in code)
    return tmp.name, f"{safe_code}-evaluated.zip"
