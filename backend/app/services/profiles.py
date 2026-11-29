"""Own-profile operations (`/me`)."""

from __future__ import annotations

from sqlalchemy import select, update

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import Profile, UserRole
from app.db.session import Database
from app.schemas.users import MeUpdate

ADMIN_PERMISSIONS = [
    "teachers.manage",
    "exams.manage",
    "submissions.manage",
    "assignments.manage",
    "results.review",
    "results.approve",
    "audit.read",
    "settings.manage",
]
TEACHER_PERMISSIONS = ["assignments.read_own", "evaluations.write_own"]


def permissions_for(role: UserRole) -> list[str]:
    return list(ADMIN_PERMISSIONS if role is UserRole.admin else TEACHER_PERMISSIONS)


async def get_me(db: Database, user: CurrentUser) -> Profile:
    async with db.user_tx(user.claims_json) as session:
        profile = await session.scalar(select(Profile).where(Profile.id == user.id))
    if profile is None:  # deleted between dependency and here
        raise AppError(404, "NOT_FOUND", "Profile not found")
    return profile


async def update_me(db: Database, user: CurrentUser, data: MeUpdate, ctx: AuditContext) -> Profile:
    changes: dict[str, str | None] = {}
    if "full_name" in data.model_fields_set:
        if not data.full_name:
            raise AppError(
                422,
                "VALIDATION_ERROR",
                "Full name cannot be empty",
                [{"field": "full_name", "issue": "required"}],
            )
        changes["full_name"] = data.full_name
    if "phone" in data.model_fields_set:
        changes["phone"] = data.phone

    async with db.user_tx(user.claims_json) as session:
        current = await session.scalar(select(Profile).where(Profile.id == user.id))
        if current is None:
            raise AppError(404, "NOT_FOUND", "Profile not found")
        before = {k: getattr(current, k) for k in changes}
        if changes and before != changes:
            await session.execute(update(Profile).where(Profile.id == user.id).values(**changes))
            await write_audit(
                session,
                ctx,
                action="profile.update",
                entity_type="profile",
                entity_id=user.id,
                before=before,
                after=changes,
            )
            await session.refresh(current)
        return current
