"""Google Classroom / Forms (docs/03 §11). Administrators only, except the OAuth callback, which
Google's redirect reaches without our session: it is protected by the single-use `state`."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request, status
from fastapi.responses import RedirectResponse

from app.api.v1.submissions import SettingsDep
from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep
from app.services import google as svc

router = APIRouter(tags=["integrations"])

GoogleId = Annotated[str, Path(max_length=200, pattern=r"^[A-Za-z0-9_-]+$")]


@router.get("/integrations/google", response_model=list[svc.IntegrationOut])
async def list_integrations(admin: AdminUser, db: DatabaseDep) -> list[svc.IntegrationOut]:
    return await svc.list_integrations(db, admin)


@router.post("/integrations/google/oauth/start")
async def start(
    body: svc.StartIn, request: Request, admin: AdminUser, db: DatabaseDep, settings: SettingsDep
) -> dict[str, str]:
    """Returns the Google consent URL; state and PKCE verifier stay on the server."""
    return await svc.start(db, settings, admin, body.provider, AuditContext.from_request(request))


@router.get("/integrations/google/oauth/callback", include_in_schema=False)
async def callback(
    request: Request,
    db: DatabaseDep,
    settings: SettingsDep,
    state: Annotated[str | None, Query(max_length=200)] = None,
    code: Annotated[str | None, Query(max_length=2000)] = None,
    error: Annotated[str | None, Query(max_length=200)] = None,
) -> RedirectResponse:
    target = await svc.callback(
        db, settings, state, code, error, AuditContext.from_request(request)
    )
    return RedirectResponse(target, status_code=status.HTTP_303_SEE_OTHER)


@router.delete("/integrations/google/{integration_id}", status_code=status.HTTP_204_NO_CONTENT)
async def disconnect(
    integration_id: uuid.UUID,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    settings: SettingsDep,
) -> None:
    await svc.disconnect(db, settings, admin, integration_id, AuditContext.from_request(request))


@router.get("/integrations/google/{integration_id}/classroom/courses")
async def courses(
    integration_id: uuid.UUID, admin: AdminUser, db: DatabaseDep, settings: SettingsDep
) -> list[dict[str, Any]]:
    return await svc.courses(db, settings, admin, integration_id)


@router.get("/integrations/google/{integration_id}/classroom/courses/{course_id}/coursework")
async def coursework(
    integration_id: uuid.UUID,
    course_id: GoogleId,
    admin: AdminUser,
    db: DatabaseDep,
    settings: SettingsDep,
) -> list[dict[str, Any]]:
    return await svc.coursework(db, settings, admin, integration_id, course_id)


@router.get("/integrations/google/{integration_id}/forms/{form_id}")
async def form(
    integration_id: uuid.UUID,
    form_id: GoogleId,
    admin: AdminUser,
    db: DatabaseDep,
    settings: SettingsDep,
) -> dict[str, Any]:
    return await svc.form(db, settings, admin, integration_id, form_id)


@router.get("/exams/{exam_id}/external-sources", response_model=list[svc.SourceOut])
async def list_sources(
    exam_id: uuid.UUID, admin: AdminUser, db: DatabaseDep
) -> list[svc.SourceOut]:
    return await svc.list_sources(db, admin, exam_id)


@router.post(
    "/exams/{exam_id}/external-sources",
    response_model=svc.SourceOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_source(
    exam_id: uuid.UUID,
    body: svc.SourceIn,
    request: Request,
    admin: AdminUser,
    db: DatabaseDep,
    settings: SettingsDep,
) -> svc.SourceOut:
    return await svc.create_source(
        db, settings, admin, exam_id, body, AuditContext.from_request(request)
    )


@router.post(
    "/exams/{exam_id}/external-sources/{source_id}:import", status_code=status.HTTP_202_ACCEPTED
)
async def request_import(
    exam_id: uuid.UUID, source_id: uuid.UUID, request: Request, admin: AdminUser, db: DatabaseDep
) -> dict[str, Any]:
    """Queues the import job (same validation as manual uploads; idempotent)."""
    return await svc.request_import(
        db, admin, exam_id, source_id, AuditContext.from_request(request)
    )
