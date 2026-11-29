from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.v1.submissions import SettingsDep, StorageDep
from app.audit import AuditContext
from app.core.deps import AdminUser, CurrentUserDep, DatabaseDep
from app.db.models import ExamStatus
from app.schemas.common import Page, PageParams
from app.schemas.exams import (
    ActiveSchemeOut,
    ExamCreate,
    ExamOut,
    ExamUpdate,
    SchemeCreate,
    SchemeDocumentRequest,
    SchemeDocumentSlot,
    SchemeOut,
    StructureIn,
    StructureOut,
)
from app.schemas.submissions import FileUrl
from app.services import exam_structure, exams, schemes

router = APIRouter(prefix="/exams", tags=["exams"])


@router.get("", response_model=Page[ExamOut])
async def list_exams(
    admin: AdminUser,
    db: DatabaseDep,
    page: Annotated[PageParams, Depends()],
    status: ExamStatus | None = None,
    academic_year: Annotated[str | None, Query(pattern=r"^\d{4}-\d{2}$")] = None,
    q: Annotated[str | None, Query(max_length=100)] = None,
    sort: Annotated[str, Query(max_length=30)] = "-created_at",
) -> Page[ExamOut]:
    items, total = await exams.list_exams(db, admin, page, status, academic_year, q, sort)
    return Page[ExamOut](
        items=[ExamOut.model_validate(e) for e in items],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("", response_model=ExamOut, status_code=status.HTTP_201_CREATED)
async def create_exam(
    body: ExamCreate, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    return ExamOut.model_validate(
        await exams.create_exam(db, admin, body, AuditContext.from_request(request))
    )


@router.get("/{exam_id}", response_model=ExamOut)
async def get_exam(exam_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> ExamOut:
    """Admins: any exam. Teachers: exams they hold an assignment in (others are 404)."""
    return ExamOut.model_validate(await exams.get_exam(db, user, exam_id))


@router.patch("/{exam_id}", response_model=ExamOut)
async def update_exam(
    exam_id: uuid.UUID, body: ExamUpdate, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    return ExamOut.model_validate(
        await exams.update_exam(db, admin, exam_id, body, AuditContext.from_request(request))
    )


async def _transition(
    exam_id: uuid.UUID, action: str, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    exam = await exams.transition(db, admin, exam_id, action, AuditContext.from_request(request))
    return ExamOut.model_validate(exam)


@router.post("/{exam_id}:publish", response_model=ExamOut)
async def publish_exam(
    exam_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    """Validates the structure (totals consistent) and moves the exam to `published`."""
    return await _transition(exam_id, "publish", request, admin, db)


@router.post("/{exam_id}:unpublish", response_model=ExamOut)
async def unpublish_exam(
    exam_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    """Back to `draft` to correct the structure before evaluation starts (ADR 0002)."""
    return await _transition(exam_id, "unpublish", request, admin, db)


@router.post("/{exam_id}:start-evaluation", response_model=ExamOut)
async def start_evaluation(
    exam_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    return await _transition(exam_id, "start_evaluation", request, admin, db)


@router.post("/{exam_id}:archive", response_model=ExamOut)
async def archive_exam(
    exam_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> ExamOut:
    return await _transition(exam_id, "archive", request, admin, db)


@router.get("/{exam_id}/structure", response_model=StructureOut)
async def get_structure(exam_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep) -> StructureOut:
    """Teachers: only for exams they are assigned to."""
    return await exam_structure.get_structure(db, user, exam_id)


@router.put("/{exam_id}/structure", response_model=StructureOut)
async def replace_structure(
    exam_id: uuid.UUID, body: StructureIn, request: Request, admin: AdminUser, db: DatabaseDep
) -> StructureOut:
    """Replace the whole tree atomically (draft only). Include `id` to keep existing rows."""
    return await exam_structure.replace_structure(
        db, admin, exam_id, body, AuditContext.from_request(request)
    )


@router.get("/{exam_id}/questions/{question_id}/marking-schemes", response_model=list[SchemeOut])
async def list_scheme_versions(
    exam_id: uuid.UUID, question_id: uuid.UUID, admin: AdminUser, db: DatabaseDep
) -> list[SchemeOut]:
    rows = await schemes.list_versions(db, admin, exam_id, question_id)
    return [SchemeOut.model_validate(s) for s in rows]


@router.post(
    "/{exam_id}/questions/{question_id}/marking-schemes",
    response_model=SchemeOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_scheme_version(
    exam_id: uuid.UUID,
    question_id: uuid.UUID,
    body: SchemeCreate,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> SchemeOut:
    """New version; it becomes the active one. Earlier versions stay as history."""
    scheme = await schemes.create_version(
        db,
        admin,
        exam_id,
        question_id,
        body,
        AuditContext.from_request(request),
        storage,
        settings,
    )
    return SchemeOut.model_validate(scheme)


@router.get("/{exam_id}/marking-schemes/active", response_model=list[ActiveSchemeOut])
async def active_schemes(
    exam_id: uuid.UUID, user: CurrentUserDep, db: DatabaseDep
) -> list[ActiveSchemeOut]:
    """Teachers: only for exams they are assigned to."""
    return await schemes.active_schemes(db, user, exam_id)


@router.post("/{exam_id}/scheme-documents/upload-url", response_model=SchemeDocumentSlot)
async def scheme_document_upload_url(
    exam_id: uuid.UUID,
    body: SchemeDocumentRequest,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> SchemeDocumentSlot:
    """Signed upload URL for a reference PDF; pass `document_path` when creating a version."""
    return await schemes.request_document_upload(
        db, storage, settings, admin, exam_id, body, AuditContext.from_request(request)
    )


@router.get("/{exam_id}/marking-schemes/{scheme_id}/document-url", response_model=FileUrl)
async def scheme_document_url(
    exam_id: uuid.UUID,
    scheme_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    storage: StorageDep,
    settings: SettingsDep,
) -> FileUrl:
    """Short-lived signed URL for a scheme document. Audited."""
    url = await schemes.document_url(
        db, storage, settings, admin, exam_id, scheme_id, AuditContext.from_request(request)
    )
    return FileUrl(url=url, expires_in=settings.signed_download_seconds)
