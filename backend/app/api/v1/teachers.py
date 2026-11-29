from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status

from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep
from app.core.errors import AppError
from app.integrations.supabase_auth import AuthAdmin
from app.schemas.common import Page, PageParams
from app.schemas.users import (
    ImportResult,
    ProfileOut,
    TeacherActionOut,
    TeacherCreate,
    TeacherDetailOut,
    TeacherUpdate,
    WorkloadOut,
)
from app.services import teachers as svc

router = APIRouter(prefix="/teachers", tags=["teachers"])


def get_auth_admin(request: Request) -> AuthAdmin:
    auth_admin: AuthAdmin = request.app.state.auth_admin
    return auth_admin


def invite_redirect(request: Request) -> str | None:
    redirect: str | None = request.app.state.invite_redirect_url
    return redirect


AuthAdminDep = Annotated[AuthAdmin, Depends(get_auth_admin)]
RedirectDep = Annotated[str | None, Depends(invite_redirect)]


@router.get("", response_model=Page[ProfileOut])
async def list_teachers(
    admin: AdminUser,
    db: DatabaseDep,
    page: Annotated[PageParams, Depends()],
    q: Annotated[str | None, Query(max_length=100)] = None,
    department: Annotated[str | None, Query(max_length=120)] = None,
    is_active: bool | None = None,
    sort: Annotated[str, Query(max_length=30)] = "full_name",
) -> Page[ProfileOut]:
    items, total = await svc.list_teachers(db, admin, page, q, department, is_active, sort)
    return Page[ProfileOut](
        items=[ProfileOut.model_validate(p) for p in items],
        page=page.page,
        page_size=page.page_size,
        total=total,
    )


@router.post("", response_model=ProfileOut, status_code=status.HTTP_201_CREATED)
async def invite_teacher(
    body: TeacherCreate,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    auth_admin: AuthAdminDep,
    redirect: RedirectDep,
) -> ProfileOut:
    """Creates the login (Supabase invite email) and the teacher profile."""
    profile = await svc.invite_teacher(
        db, admin, auth_admin, body, AuditContext.from_request(request), redirect
    )
    return ProfileOut.model_validate(profile)


_MAX_CSV = svc.IMPORT_MAX_BYTES


@router.post("/import", response_model=ImportResult)
async def import_teachers(
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    auth_admin: AuthAdminDep,
    redirect: RedirectDep,
    dry_run: bool = True,
) -> ImportResult:
    """Body: `text/csv` with header `email,full_name[,employee_code,department,phone]`.
    `dry_run=true` (default) validates without inviting anyone."""
    content_type = request.headers.get("content-type", "").split(";")[0].strip().lower()
    if content_type not in ("text/csv", "text/plain", "application/csv"):
        raise AppError(415, "UNSUPPORTED_MEDIA_TYPE", "Send the CSV file as text/csv")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > _MAX_CSV:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "CSV file is larger than 1 MB")
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > _MAX_CSV:
            raise AppError(413, "PAYLOAD_TOO_LARGE", "CSV file is larger than 1 MB")
    return await svc.import_teachers(
        db, admin, auth_admin, bytes(raw), dry_run, AuditContext.from_request(request), redirect
    )


@router.get("/{teacher_id}", response_model=TeacherDetailOut)
async def get_teacher(teacher_id: uuid.UUID, admin: AdminUser, db: DatabaseDep) -> TeacherDetailOut:
    """Profile plus workload (live assignments by status)."""
    from app.services.bundles import teacher_workload

    profile = ProfileOut.model_validate(await svc.get_teacher(db, admin, teacher_id))
    w = await teacher_workload(db, admin, teacher_id)
    return TeacherDetailOut(
        **profile.model_dump(),
        workload=WorkloadOut(
            bundles=w.bundles,
            assigned=w.progress.assigned,
            in_progress=w.progress.in_progress,
            submitted=w.progress.submitted,
        ),
    )


@router.patch("/{teacher_id}", response_model=ProfileOut)
async def update_teacher(
    teacher_id: uuid.UUID,
    body: TeacherUpdate,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
) -> ProfileOut:
    profile = await svc.update_teacher(
        db, admin, teacher_id, body, AuditContext.from_request(request)
    )
    return ProfileOut.model_validate(profile)


def _action(result: svc.ActionResult) -> TeacherActionOut:
    return TeacherActionOut(
        teacher=ProfileOut.model_validate(result.teacher),
        auth_sync=result.auth_sync,
        message=result.message,
    )


@router.post("/{teacher_id}:deactivate", response_model=TeacherActionOut)
async def deactivate_teacher(
    teacher_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    auth_admin: AuthAdminDep,
) -> TeacherActionOut:
    return _action(
        await svc.set_active(
            db, admin, auth_admin, teacher_id, False, AuditContext.from_request(request)
        )
    )


@router.post("/{teacher_id}:activate", response_model=TeacherActionOut)
async def activate_teacher(
    teacher_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    auth_admin: AuthAdminDep,
) -> TeacherActionOut:
    return _action(
        await svc.set_active(
            db, admin, auth_admin, teacher_id, True, AuditContext.from_request(request)
        )
    )


@router.post("/{teacher_id}:resend-invite", response_model=TeacherActionOut)
async def resend_invite(
    teacher_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    auth_admin: AuthAdminDep,
    redirect: RedirectDep,
) -> TeacherActionOut:
    return _action(
        await svc.resend_invite(
            db, admin, auth_admin, teacher_id, AuditContext.from_request(request), redirect
        )
    )
