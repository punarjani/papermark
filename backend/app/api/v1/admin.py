"""Audit log and settings (docs/03 §12). Administrators only."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import Response

from app.audit import AuditContext
from app.core.deps import AdminUser, DatabaseDep
from app.services import admin as svc

router = APIRouter(tags=["admin"])


def audit_filter(
    actor_id: uuid.UUID | None = None,
    entity_type: Annotated[str | None, Query(max_length=60)] = None,
    entity_id: uuid.UUID | None = None,
    exam_id: uuid.UUID | None = None,
    action: Annotated[str | None, Query(max_length=80)] = None,
    since: datetime | None = None,
    until: datetime | None = None,
) -> svc.AuditFilter:
    return svc.AuditFilter(
        actor_id=actor_id,
        entity_type=entity_type,
        entity_id=entity_id,
        exam_id=exam_id,
        action=action,
        since=since,
        until=until,
    )


FilterDep = Annotated[svc.AuditFilter, Depends(audit_filter)]


@router.get("/audit-logs", response_model=svc.AuditPage)
async def audit_logs(
    admin: AdminUser,
    db: DatabaseDep,
    f: FilterDep,
    before: datetime | None = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> svc.AuditPage:
    """Newest first; page with `before` = the previous page's `next_before`."""
    return await svc.audit_page(db, admin, f, before, limit)


@router.get("/audit-logs/export")
async def audit_export(
    request: Request, admin: AdminUser, db: DatabaseDep, f: FilterDep
) -> Response:
    data = await svc.audit_export(db, admin, f, AuditContext.from_request(request))
    return Response(
        data,
        media_type="text/csv; charset=utf-8",
        headers={
            "Content-Disposition": 'attachment; filename="papermark-audit.csv"',
            "Cache-Control": "no-store",
        },
    )


@router.get("/settings")
async def get_settings(admin: AdminUser, db: DatabaseDep) -> dict[str, Any]:
    return await svc.get_settings(db, admin)


@router.patch("/settings")
async def patch_settings(
    body: svc.SettingsIn, request: Request, admin: AdminUser, db: DatabaseDep
) -> dict[str, Any]:
    return await svc.patch_settings(db, admin, body, AuditContext.from_request(request))
