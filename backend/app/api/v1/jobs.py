"""Jobs, evaluated-PDF downloads and export (docs/03 §9). Administrators only."""

from __future__ import annotations

import os
import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask

from app.api.v1.submissions import SettingsDep, StorageDep
from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep
from app.db.models import JobStatus
from app.services import jobs as svc
from app.services.jobs import JobOut

router = APIRouter(tags=["jobs"])


@router.get("/jobs", response_model=list[JobOut])
async def list_jobs(
    admin: AdminUser,
    db: DatabaseDep,
    type_: Annotated[str | None, Query(alias="type", max_length=40)] = None,
    status_: Annotated[JobStatus | None, Query(alias="status")] = None,
    limit: Annotated[int, Query(ge=1, le=500)] = 100,
) -> list[JobOut]:
    return await svc.list_jobs(db, admin, type_, status_, limit)


@router.get("/jobs/{job_id}", response_model=JobOut)
async def get_job(job_id: uuid.UUID, admin: AdminUser, db: DatabaseDep) -> JobOut:
    return await svc.get_job(db, admin, job_id)


@router.post("/jobs/{job_id}:retry", response_model=JobOut)
async def retry(job_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep) -> JobOut:
    return await svc.retry(db, admin, job_id, AuditContext.from_request(request))


@router.post("/jobs/{job_id}:cancel", response_model=JobOut)
async def cancel(job_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep) -> JobOut:
    return await svc.cancel(db, admin, job_id, AuditContext.from_request(request))


@router.post(
    "/submissions/{submission_id}/evaluated-pdf:regenerate",
    status_code=status.HTTP_202_ACCEPTED,
)
async def regenerate(
    submission_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> dict[str, str]:
    await svc.regenerate(db, admin, submission_id, AuditContext.from_request(request))
    return {"status": "queued"}


@router.get("/submissions/{submission_id}/evaluated-pdf-url")
async def evaluated_pdf_url(
    submission_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    """Signed 5-minute URL for the latest evaluated PDF (audited)."""
    return await svc.evaluated_pdf_url(
        db, storage, settings, admin, submission_id, AuditContext.from_request(request)
    )


@router.get("/exams/{exam_id}/evaluated-pdfs.zip")
async def export_zip(
    exam_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    approved_only: bool = True,
) -> FileResponse:
    path, name = await svc.export_zip(
        db, storage, admin, exam_id, approved_only, AuditContext.from_request(request)
    )
    return FileResponse(
        path,
        media_type="application/zip",
        filename=name,
        headers={"Cache-Control": "no-store"},
        background=BackgroundTask(os.unlink, path),
    )
