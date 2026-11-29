"""Teacher management (docs/03 §3). Admin only; every change is audited.

Invitation flow (invite-only, docs/06 §2):
1. Validate input and check for an existing profile with the same email / employee code.
2. Supabase Auth Admin API `invite` creates the auth user and emails a set-password link.
3. The profile row (role `teacher`) is inserted with an audit row in one transaction.
4. If step 3 fails, the just-created auth user is deleted (compensation), so no login
   exists without a PaperMark profile. A login without a profile is refused anyway (403).
"""

from __future__ import annotations

import csv
import io
import logging
import uuid
from dataclasses import dataclass
from typing import Any, Literal

from pydantic import ValidationError
from sqlalchemy import func, insert, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.audit import AuditContext, write_audit
from app.core.deps import CurrentUser
from app.core.errors import AppError
from app.db.models import Profile, UserRole
from app.db.session import Database
from app.integrations.supabase_auth import AuthAdmin
from app.schemas.common import PageParams
from app.schemas.users import ImportResult, ImportRowResult, TeacherCreate, TeacherUpdate

logger = logging.getLogger("papermark.teachers")

# Text columns sort case-insensitively, independent of the database collation.
SORTS: dict[str, Any] = {
    "full_name": func.lower(Profile.full_name),
    "email": func.lower(Profile.email),
    "created_at": Profile.created_at,
    "last_login_at": Profile.last_login_at,
    "department": func.lower(Profile.department),
}
IMPORT_MAX_ROWS = 500
# Each real row sends an invite email through Supabase Auth; keep one request well inside the
# client timeout and the mail provider's rate limits. Validation (dry run) allows the full 500.
IMPORT_MAX_INVITES = 100
IMPORT_MAX_BYTES = 1_000_000
IMPORT_COLUMNS = ("email", "full_name", "employee_code", "department", "phone")
_AUDIT_FIELDS = ("email", "full_name", "employee_code", "department", "phone", "is_active")


def _snapshot(p: Profile) -> dict[str, Any]:
    return {f: getattr(p, f) for f in _AUDIT_FIELDS}


def not_found() -> AppError:
    return AppError(404, "NOT_FOUND", "Teacher not found")


async def _get_teacher(session: AsyncSession, teacher_id: uuid.UUID) -> Profile:
    profile = await session.scalar(
        select(Profile).where(Profile.id == teacher_id, Profile.role == UserRole.teacher)
    )
    if profile is None:
        raise not_found()
    return profile


async def list_teachers(
    db: Database,
    admin: CurrentUser,
    page: PageParams,
    q: str | None,
    department: str | None,
    is_active: bool | None,
    sort: str,
) -> tuple[list[Profile], int]:
    desc = sort.startswith("-")
    column = SORTS.get(sort.lstrip("-"))
    if column is None:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Unsupported sort",
            [{"field": "sort", "issue": "allowed: " + ", ".join(sorted(SORTS))}],
        )
    conditions = [Profile.role == UserRole.teacher]
    if q:
        pattern = (
            "%"
            + q.strip().lower().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_")
            + "%"
        )
        conditions.append(
            or_(
                func.lower(Profile.full_name).like(pattern, escape="\\"),
                func.lower(Profile.email).like(pattern, escape="\\"),
                func.lower(func.coalesce(Profile.employee_code, "")).like(pattern, escape="\\"),
            )
        )
    if department:
        conditions.append(func.lower(Profile.department) == department.strip().lower())
    if is_active is not None:
        conditions.append(Profile.is_active.is_(is_active))

    order = column.desc().nulls_last() if desc else column.asc().nulls_last()
    async with db.user_tx(admin.claims_json) as session:
        total = await session.scalar(select(func.count()).select_from(Profile).where(*conditions))
        rows = await session.scalars(
            select(Profile)
            .where(*conditions)
            .order_by(order, Profile.id)
            .offset(page.offset)
            .limit(page.page_size)
        )
        return list(rows), int(total or 0)


async def get_teacher(db: Database, admin: CurrentUser, teacher_id: uuid.UUID) -> Profile:
    async with db.user_tx(admin.claims_json) as session:
        return await _get_teacher(session, teacher_id)


async def _ensure_unique(
    session: AsyncSession,
    email: str | None,
    employee_code: str | None,
    exclude_id: uuid.UUID | None = None,
) -> None:
    if email:
        stmt = select(Profile.id).where(func.lower(Profile.email) == email.lower())
        if exclude_id:
            stmt = stmt.where(Profile.id != exclude_id)
        if await session.scalar(stmt):
            raise AppError(
                409,
                "CONFLICT",
                "A user with this email already exists",
                [{"field": "email", "issue": "duplicate"}],
            )
    if employee_code:
        stmt = select(Profile.id).where(Profile.employee_code == employee_code)
        if exclude_id:
            stmt = stmt.where(Profile.id != exclude_id)
        if await session.scalar(stmt):
            raise AppError(
                409,
                "CONFLICT",
                "This employee code is already in use",
                [{"field": "employee_code", "issue": "duplicate"}],
            )


async def invite_teacher(
    db: Database,
    admin: CurrentUser,
    auth_admin: AuthAdmin,
    data: TeacherCreate,
    ctx: AuditContext,
    redirect_to: str | None,
) -> Profile:
    async with db.user_tx(admin.claims_json) as session:
        await _ensure_unique(session, data.email, data.employee_code)

    auth_user = await auth_admin.invite(data.email, redirect_to)
    values = {
        "id": auth_user.id,
        "email": data.email,
        "full_name": data.full_name,
        "role": UserRole.teacher,
        "employee_code": data.employee_code,
        "department": data.department,
        "phone": data.phone,
        "is_active": True,
    }
    try:
        async with db.user_tx(admin.claims_json) as session:
            await session.execute(insert(Profile).values(**values))
            await write_audit(
                session,
                ctx,
                action="teacher.invite",
                entity_type="profile",
                entity_id=auth_user.id,
                after={k: v for k, v in values.items() if k not in ("id", "role")},
            )
            profile = await _get_teacher(session, auth_user.id)
    except Exception as exc:
        await _compensate(auth_admin, auth_user.id)
        if isinstance(exc, IntegrityError):
            raise AppError(409, "CONFLICT", "A user with these details already exists") from exc
        raise
    return profile


async def _compensate(auth_admin: AuthAdmin, user_id: uuid.UUID) -> None:
    try:
        await auth_admin.delete_user(user_id)
    except Exception:
        logger.error("Compensation failed: auth user without profile", extra={"user": str(user_id)})


async def update_teacher(
    db: Database,
    admin: CurrentUser,
    teacher_id: uuid.UUID,
    data: TeacherUpdate,
    ctx: AuditContext,
) -> Profile:
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    if "full_name" in changes and not changes["full_name"]:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Full name cannot be empty",
            [{"field": "full_name", "issue": "required"}],
        )
    async with db.user_tx(admin.claims_json) as session:
        teacher = await _get_teacher(session, teacher_id)
        await _ensure_unique(session, None, changes.get("employee_code"), exclude_id=teacher_id)
        before = {k: getattr(teacher, k) for k in changes}
        if changes and before != changes:
            await session.execute(update(Profile).where(Profile.id == teacher_id).values(**changes))
            await write_audit(
                session,
                ctx,
                action="teacher.update",
                entity_type="profile",
                entity_id=teacher_id,
                before=before,
                after=changes,
            )
            await session.refresh(teacher)
        return teacher


@dataclass
class ActionResult:
    teacher: Profile
    auth_sync: Literal["ok", "failed"]
    message: str | None = None


async def set_active(
    db: Database,
    admin: CurrentUser,
    auth_admin: AuthAdmin,
    teacher_id: uuid.UUID,
    active: bool,
    ctx: AuditContext,
) -> ActionResult:
    """The database flag is authoritative: an inactive profile gets 403 on its next request.
    The Supabase ban additionally stops the user from refreshing their session."""
    async with db.user_tx(admin.claims_json) as session:
        teacher = await _get_teacher(session, teacher_id)
        if teacher.is_active != active:
            await session.execute(
                update(Profile).where(Profile.id == teacher_id).values(is_active=active)
            )
            await write_audit(
                session,
                ctx,
                action="teacher.activate" if active else "teacher.deactivate",
                entity_type="profile",
                entity_id=teacher_id,
                before={"is_active": not active},
                after={"is_active": active},
            )
            await session.refresh(teacher)

    try:
        await auth_admin.set_banned(teacher_id, banned=not active)
    except AppError as exc:
        logger.warning("Auth ban sync failed", extra={"teacher": str(teacher_id), "code": exc.code})
        return ActionResult(
            teacher,
            "failed",
            "PaperMark access was updated, but the login service could not be updated: "
            + exc.message
            + ". Repeat the action to retry.",
        )
    return ActionResult(teacher, "ok")


async def resend_invite(
    db: Database,
    admin: CurrentUser,
    auth_admin: AuthAdmin,
    teacher_id: uuid.UUID,
    ctx: AuditContext,
    redirect_to: str | None,
) -> ActionResult:
    async with db.user_tx(admin.claims_json) as session:
        teacher = await _get_teacher(session, teacher_id)
    if not teacher.is_active:
        raise AppError(409, "INVALID_STATE", "Activate the teacher before resending the invite")

    auth_user = await auth_admin.get_user(teacher_id)
    if auth_user is None:
        raise AppError(409, "INVALID_STATE", "No login exists for this teacher")
    if auth_user.confirmed:
        # Already accepted: a new invite is not possible; send a password reset instead.
        await auth_admin.send_password_reset(teacher.email, redirect_to)
        action = "teacher.password_reset_sent"
        message = "Invite already accepted; a password reset email was sent."
    else:
        await auth_admin.invite(teacher.email, redirect_to)
        action = "teacher.invite_resent"
        message = "Invitation email sent again."

    async with db.user_tx(admin.claims_json) as session:
        await write_audit(session, ctx, action=action, entity_type="profile", entity_id=teacher_id)
    return ActionResult(teacher, "ok", message)


def parse_csv(raw: bytes) -> list[dict[str, str]]:
    if len(raw) > IMPORT_MAX_BYTES:
        raise AppError(413, "PAYLOAD_TOO_LARGE", "CSV file is larger than 1 MB")
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as exc:
        raise AppError(422, "VALIDATION_ERROR", "CSV must be UTF-8 encoded") from exc
    reader = csv.DictReader(io.StringIO(text))
    header = [h.strip().lower() for h in (reader.fieldnames or [])]
    if "email" not in header or "full_name" not in header:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "CSV header must include email and full_name",
            [{"field": "header", "issue": "allowed: " + ", ".join(IMPORT_COLUMNS)}],
        )
    unknown = [h for h in header if h and h not in IMPORT_COLUMNS]
    if unknown:
        raise AppError(
            422,
            "VALIDATION_ERROR",
            "Unknown CSV columns: " + ", ".join(unknown),
            [{"field": "header", "issue": "allowed: " + ", ".join(IMPORT_COLUMNS)}],
        )
    rows: list[dict[str, str]] = []
    for record in reader:
        clean = {
            (k or "").strip().lower(): (v or "").strip() for k, v in record.items() if k is not None
        }
        if not any(clean.values()):
            continue  # blank line
        rows.append(clean)
        if len(rows) > IMPORT_MAX_ROWS:
            raise AppError(413, "PAYLOAD_TOO_LARGE", f"At most {IMPORT_MAX_ROWS} rows per import")
    if not rows:
        raise AppError(422, "VALIDATION_ERROR", "CSV contains no data rows")
    return rows


async def import_teachers(
    db: Database,
    admin: CurrentUser,
    auth_admin: AuthAdmin,
    raw: bytes,
    dry_run: bool,
    ctx: AuditContext,
    redirect_to: str | None,
) -> ImportResult:
    rows = parse_csv(raw)
    if not dry_run and len(rows) > IMPORT_MAX_INVITES:
        raise AppError(
            413,
            "PAYLOAD_TOO_LARGE",
            f"Invite at most {IMPORT_MAX_INVITES} teachers per import; split the file.",
        )
    results: list[ImportRowResult] = []
    seen_emails: set[str] = set()
    seen_codes: set[str] = set()

    for index, row in enumerate(rows, start=2):  # row 1 is the header
        try:
            data = TeacherCreate(**{k: (v or None) for k, v in row.items() if k in IMPORT_COLUMNS})
        except ValidationError as exc:
            problems = "; ".join(
                f"{'.'.join(str(p) for p in e['loc'])}: {e['msg']}" for e in exc.errors()
            )
            results.append(
                ImportRowResult(row=index, email=row.get("email"), status="error", message=problems)
            )
            continue
        if data.email in seen_emails or (data.employee_code and data.employee_code in seen_codes):
            results.append(
                ImportRowResult(
                    row=index,
                    email=data.email,
                    status="error",
                    message="Duplicate email or employee code in file",
                )
            )
            continue
        seen_emails.add(data.email)
        if data.employee_code:
            seen_codes.add(data.employee_code)

        try:
            if dry_run:
                async with db.user_tx(admin.claims_json) as session:
                    await _ensure_unique(session, data.email, data.employee_code)
                results.append(ImportRowResult(row=index, email=data.email, status="valid"))
            else:
                profile = await invite_teacher(db, admin, auth_admin, data, ctx, redirect_to)
                results.append(
                    ImportRowResult(
                        row=index, email=data.email, status="created", teacher_id=profile.id
                    )
                )
        except AppError as exc:
            status: Literal["skipped", "error"] = "skipped" if exc.status_code == 409 else "error"
            results.append(
                ImportRowResult(row=index, email=data.email, status=status, message=exc.message)
            )
            if exc.code in ("NOT_CONFIGURED", "RATE_LIMITED"):
                break  # every following row would fail the same way

    if not dry_run:
        async with db.user_tx(admin.claims_json) as session:
            await write_audit(
                session,
                ctx,
                action="teacher.import",
                entity_type="profile",
                after={
                    "rows": len(rows),
                    "created": sum(r.status == "created" for r in results),
                    "skipped": sum(r.status == "skipped" for r in results),
                    "errors": sum(r.status == "error" for r in results),
                },
            )
    return ImportResult(
        dry_run=dry_run,
        total_rows=len(rows),
        created=sum(r.status == "created" for r in results),
        valid=sum(r.status == "valid" for r in results),
        skipped=sum(r.status == "skipped" for r in results),
        errors=sum(r.status == "error" for r in results),
        rows=results,
    )
