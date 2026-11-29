"""Request dependencies: database access, current user and role guards.

Authorization layer 1 of 3 (docs/06 §3): every router declares `require_admin`,
`require_teacher` or `get_current_user`. Services add object-level checks and Postgres RLS
applies to user-scoped transactions.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy import select, update

from app.audit import AuditContext, write_audit
from app.core.errors import AppError
from app.core.security import TokenClaims, TokenError, TokenVerifier, claims_json
from app.db.models import Profile, UserRole
from app.db.session import Database

logger = logging.getLogger("papermark.auth")

# last_login_at is bookkeeping; refresh it at most this often per user.
LAST_SEEN_REFRESH = timedelta(minutes=15)
# A request after this much inactivity is audited as the start of a new working session.
SESSION_START_GAP = timedelta(hours=8)

_UNAUTHENTICATED_HEADERS = {"WWW-Authenticate": 'Bearer realm="papermark"'}


def unauthenticated(message: str = "Authentication required") -> AppError:
    return AppError(401, "UNAUTHENTICATED", message, headers=_UNAUTHENTICATED_HEADERS)


def get_database(request: Request) -> Database:
    db: Database | None = getattr(request.app.state, "db", None)
    if db is None:
        raise AppError(503, "SERVICE_UNAVAILABLE", "Database is not configured")
    return db


def get_token_verifier(request: Request) -> TokenVerifier:
    verifier: TokenVerifier = request.app.state.token_verifier
    return verifier


async def get_token_claims(
    request: Request, verifier: Annotated[TokenVerifier, Depends(get_token_verifier)]
) -> TokenClaims:
    header = request.headers.get("authorization", "")
    scheme, _, token = header.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise unauthenticated()
    try:
        return await verifier.verify(token.strip())
    except TokenError as exc:
        # The reason is safe (no token content) and useful when diagnosing clients.
        logger.info("Rejected access token", extra={"reason": str(exc)})
        raise unauthenticated("Invalid or expired session") from exc


@dataclass(frozen=True)
class CurrentUser:
    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    claims: TokenClaims

    @property
    def claims_json(self) -> str:
        return claims_json(self.claims)

    @property
    def is_admin(self) -> bool:
        return self.role is UserRole.admin


async def get_current_user(
    request: Request,
    claims: Annotated[TokenClaims, Depends(get_token_claims)],
    db: Annotated[Database, Depends(get_database)],
) -> CurrentUser:
    async with db.user_tx(claims_json(claims)) as session:
        profile = await session.scalar(select(Profile).where(Profile.id == claims.sub))
    if profile is None:
        # Valid Supabase user without a PaperMark account (e.g. never invited).
        raise AppError(403, "FORBIDDEN", "No PaperMark account is linked to this login")
    if not profile.is_active:
        raise AppError(403, "FORBIDDEN", "This account has been deactivated")

    await _record_activity(request, db, profile)
    return CurrentUser(
        id=profile.id,
        email=profile.email,
        full_name=profile.full_name,
        role=profile.role,
        claims=claims,
    )


async def _record_activity(request: Request, db: Database, profile: Profile) -> None:
    now = datetime.now(UTC)
    last = profile.last_login_at
    if last is not None and now - last < LAST_SEEN_REFRESH:
        return
    try:
        async with db.system_tx() as session:
            await session.execute(
                update(Profile).where(Profile.id == profile.id).values(last_login_at=now)
            )
            if last is None or now - last >= SESSION_START_GAP:
                await write_audit(
                    session,
                    AuditContext.from_request(request),
                    action="auth.session_start",
                    entity_type="profile",
                    entity_id=profile.id,
                    actor_id=profile.id,
                )
    except Exception:  # bookkeeping must never block a request
        logger.warning("Could not record user activity", exc_info=True)


CurrentUserDep = Annotated[CurrentUser, Depends(get_current_user)]


async def require_admin(user: CurrentUserDep) -> CurrentUser:
    if user.role is not UserRole.admin:
        raise AppError(403, "FORBIDDEN", "Administrator access required")
    return user


async def require_teacher(user: CurrentUserDep) -> CurrentUser:
    if user.role is not UserRole.teacher:
        raise AppError(403, "FORBIDDEN", "Teacher access required")
    return user


AdminUser = Annotated[CurrentUser, Depends(require_admin)]
TeacherUser = Annotated[CurrentUser, Depends(require_teacher)]
DatabaseDep = Annotated[Database, Depends(get_database)]
