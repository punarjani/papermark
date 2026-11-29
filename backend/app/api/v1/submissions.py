from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.audit import AuditContext
from app.config import Settings
from app.core.deps import AdminUser, CurrentUserDep, DatabaseDep
from app.db.models import SubmissionStatus
from app.schemas.common import PageParams
from app.schemas.submissions import (
    FileUrl,
    SubmissionDetail,
    SubmissionList,
    SubmissionUpdate,
    UploadRequest,
    UploadSlots,
)
from app.services import submissions as svc
from app.storage.client import Storage

router = APIRouter(tags=["submissions"])


def get_storage(request: Request) -> Storage:
    storage: Storage = request.app.state.storage
    return storage


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


StorageDep = Annotated[Storage, Depends(get_storage)]
SettingsDep = Annotated[Settings, Depends(get_settings_dep)]


@router.post("/exams/{exam_id}/submissions/upload-urls", response_model=UploadSlots)
async def request_upload_urls(
    exam_id: uuid.UUID,
    body: UploadRequest,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> UploadSlots:
    """Up to 100 files: creates `uploading` rows and returns signed upload URLs. Each item
    reports its own error (duplicate register number, size, file type)."""
    return await svc.request_uploads(
        db, storage, settings, admin, exam_id, body, AuditContext.from_request(request)
    )


@router.post("/submissions/{submission_id}:finalize", response_model=SubmissionDetail)
async def finalize_submission(
    submission_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> SubmissionDetail:
    """Validates the uploaded file and moves it to the immutable originals area, or marks the
    submission `rejected` with a reason."""
    return await svc.finalize(
        db, storage, settings, admin, submission_id, AuditContext.from_request(request)
    )


@router.get("/exams/{exam_id}/submissions", response_model=SubmissionList)
async def list_submissions(
    exam_id: uuid.UUID,
    admin: AdminUser,
    db: DatabaseDep,
    page: Annotated[PageParams, Depends()],
    status: SubmissionStatus | None = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Annotated[str, Query(max_length=30)] = "register_number",
    assigned: bool | None = None,
) -> SubmissionList:
    """`assigned=false`: scripts not yet placed in a bundle."""
    items, total, counts = await svc.list_submissions(
        db, admin, exam_id, page, status, q, sort, assigned
    )
    return SubmissionList(
        items=items, page=page.page, page_size=page.page_size, total=total, counts=counts
    )


@router.get("/submissions/{submission_id}", response_model=SubmissionDetail)
async def get_submission(
    submission_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep
) -> SubmissionDetail:
    """Teachers: only scripts assigned to them, without the student's name."""
    return await svc.get_submission(db, user, submission_id)


@router.get("/submissions/{submission_id}/file-url", response_model=FileUrl)
async def get_file_url(
    submission_id: uuid.UUID,
    request: Request,
    user: CurrentUserDep,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> FileUrl:
    """Short-lived signed URL for the original PDF. Every issuance is audited.
    Teachers: only scripts assigned to them."""
    url = await svc.file_url(
        db, storage, settings, user, submission_id, AuditContext.from_request(request)
    )
    return FileUrl(url=url, expires_in=settings.signed_download_seconds)


@router.patch("/submissions/{submission_id}", response_model=SubmissionDetail)
async def update_submission(
    submission_id: uuid.UUID,
    body: SubmissionUpdate,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
) -> SubmissionDetail:
    return await svc.update_submission(
        db, admin, submission_id, body, AuditContext.from_request(request)
    )


@router.delete("/submissions/{submission_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_submission(
    submission_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
) -> Response:
    await svc.delete_submission(
        db, storage, admin, submission_id, AuditContext.from_request(request)
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
