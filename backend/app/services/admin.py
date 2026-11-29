"""Audit log viewer/export and non-secret settings (docs/03 §12). Administrators only.

The audit log is append-only (trigger + grants); this module only reads it. Exports are
themselves audited. Settings are an allow-list of keys, each validated; secrets never live in
`app_settings` (they are environment variables).
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, field_validator
from sqlalchemy import Select, select

from app.ai import policy
from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import AppSetting, AuditLog, Profile, UserRole
from app.db.session import Database
from app.reports import analytics

EXPORT_LIMIT = 50_000


class AuditOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    occurred_at: datetime
    actor_id: uuid.UUID | None
    actor_name: str | None = None
    actor_role: UserRole | None
    action: str
    entity_type: str
    entity_id: uuid.UUID | None
    exam_id: uuid.UUID | None
    before: dict[str, Any] | None
    after: dict[str, Any] | None
    ip_address: str | None
    request_id: str | None

    @field_validator("ip_address", mode="before")
    @classmethod
    def ip_text(cls, value: object) -> str | None:
        return None if value is None else str(value)


class AuditPage(BaseModel):
    items: list[AuditOut]
    next_before: datetime | None


class AuditFilter(BaseModel):
    actor_id: uuid.UUID | None = None
    entity_type: str | None = Field(default=None, max_length=60)
    entity_id: uuid.UUID | None = None
    exam_id: uuid.UUID | None = None
    action: str | None = Field(default=None, max_length=80)
    since: datetime | None = None
    until: datetime | None = None


def _filtered(f: AuditFilter) -> Select[AuditLog, Profile]:
    stmt = select(AuditLog, Profile).outerjoin(Profile, Profile.id == AuditLog.actor_id)
    if f.actor_id:
        stmt = stmt.where(AuditLog.actor_id == f.actor_id)
    if f.entity_type:
        stmt = stmt.where(AuditLog.entity_type == f.entity_type)
    if f.entity_id:
        stmt = stmt.where(AuditLog.entity_id == f.entity_id)
    if f.exam_id:
        stmt = stmt.where(AuditLog.exam_id == f.exam_id)
    if f.action:
        # Prefix match: "result." finds every result action.
        stmt = stmt.where(AuditLog.action.startswith(f.action, autoescape=True))
    if f.since:
        stmt = stmt.where(AuditLog.occurred_at >= f.since)
    if f.until:
        stmt = stmt.where(AuditLog.occurred_at < f.until)
    return stmt


def _out(a: AuditLog, p: Profile | None) -> AuditOut:
    out = AuditOut.model_validate(a)
    out.actor_name = p.full_name if p else None
    return out


async def audit_page(
    db: Database, admin: CurrentUser, f: AuditFilter, before: datetime | None, limit: int
) -> AuditPage:
    async with db.user_tx(admin.claims_json) as session:
        stmt = _filtered(f)
        if before:
            stmt = stmt.where(AuditLog.occurred_at < before)
        rows = list(
            (
                await session.execute(stmt.order_by(AuditLog.occurred_at.desc()).limit(limit + 1))
            ).all()
        )
    items = [_out(a, p) for a, p in rows[:limit]]
    return AuditPage(items=items, next_before=items[-1].occurred_at if len(rows) > limit else None)


async def audit_export(
    db: Database, admin: CurrentUser, f: AuditFilter, ctx: AuditContext
) -> bytes:
    async with db.user_tx(admin.claims_json) as session:
        rows = list(
            (
                await session.execute(
                    _filtered(f).order_by(AuditLog.occurred_at.desc()).limit(EXPORT_LIMIT)
                )
            ).all()
        )
        await write_audit(
            session,
            ctx,
            action="audit.export",
            entity_type="audit_log",
            after={"rows": len(rows), "filter": f.model_dump(mode="json", exclude_none=True)},
        )
    header = [
        "occurred_at",
        "actor",
        "actor_role",
        "action",
        "entity_type",
        "entity_id",
        "exam_id",
        "before",
        "after",
        "ip_address",
        "request_id",
    ]
    body = []
    for a, p in rows:
        body.append(
            [
                a.occurred_at.isoformat(),
                p.full_name if p else (str(a.actor_id) if a.actor_id else "system"),
                a.actor_role.value if a.actor_role else "",
                a.action,
                a.entity_type,
                str(a.entity_id or ""),
                str(a.exam_id or ""),
                json.dumps(a.before, default=str) if a.before else "",
                json.dumps(a.after, default=str) if a.after else "",
                str(a.ip_address or ""),
                a.request_id or "",
            ]
        )
    return analytics.to_csv(header, body)


# --------------------------------------------------------------------------- settings


class SettingsIn(BaseModel):
    """Allow-listed, validated keys. AI settings have their own endpoint (/settings/ai)."""

    model_config = ConfigDict(extra="forbid")

    institution_name: str | None = Field(default=None, min_length=1, max_length=200)
    support_email: str | None = Field(
        default=None, max_length=320, pattern=r"^[^@\s]+@[^@\s]+\.[^@\s]+$"
    )
    retention_years: int | None = Field(default=None, ge=1, le=50)


DEFAULTS: dict[str, Any] = {
    "institution_name": "PaperMark",
    "support_email": None,
    "retention_years": 7,
}


async def get_settings(db: Database, admin: CurrentUser) -> dict[str, Any]:
    async with db.user_tx(admin.claims_json) as session:
        rows = {s.key: s.value for s in await session.scalars(select(AppSetting))}
    out = {k: rows.get(k, v) for k, v in DEFAULTS.items()}
    out["ai.allowed_providers"] = rows.get(policy.ALLOWED_KEY, policy.DEFAULT_ALLOWED)
    out["ai.hosted_approval_recorded"] = policy.approval_is_valid(rows.get(policy.APPROVAL_KEY))
    return out


async def patch_settings(
    db: Database, admin: CurrentUser, body: SettingsIn, ctx: AuditContext
) -> dict[str, Any]:
    changes = body.model_dump(exclude_unset=True)
    if not changes:
        raise AppError(422, "VALIDATION_ERROR", "Nothing to change")
    async with db.user_tx(admin.claims_json) as session:
        before = {}
        for key, value in changes.items():
            row = await session.scalar(select(AppSetting).where(AppSetting.key == key))
            before[key] = row.value if row else DEFAULTS.get(key)
            if row is None:
                session.add(AppSetting(key=key, value=value, updated_by=admin.id))
            else:
                row.value = value
                row.updated_by = admin.id
        await session.flush()
        await write_audit(
            session,
            ctx,
            action="settings.update",
            entity_type="app_settings",
            before=before,
            after=changes,
        )
    return await get_settings(db, admin)
