"""Server-side client for the Supabase Auth Admin API.

Uses the Supabase SECRET key, which exists only in the backend environment. Responses are
reduced to what the application needs; tokens, keys and full user objects are never logged.

Invite-only model (docs/06 §2): public sign-up is disabled in the project; users exist only
because an administrator invited them through PaperMark (or the bootstrap script).
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any, Protocol

import httpx

from app.config import Settings
from app.core.errors import AppError

logger = logging.getLogger("papermark.auth_admin")

# Supabase's "ban" is a duration; ~100 years is the conventional permanent ban.
PERMANENT_BAN = "876000h"


@dataclass(frozen=True)
class AuthUser:
    id: uuid.UUID
    email: str
    confirmed: bool


class AuthAdmin(Protocol):
    async def invite(self, email: str, redirect_to: str | None) -> AuthUser: ...
    async def get_user(self, user_id: uuid.UUID) -> AuthUser | None: ...
    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None: ...
    async def delete_user(self, user_id: uuid.UUID) -> None: ...
    async def send_password_reset(self, email: str, redirect_to: str | None) -> None: ...


def not_configured() -> AppError:
    return AppError(
        503,
        "NOT_CONFIGURED",
        "User invitations are not configured on this server (SUPABASE_SECRET_KEY missing)",
    )


class UnconfiguredAuthAdmin:
    """Used when the secret key is absent: every admin call fails clearly with 503."""

    async def invite(self, email: str, redirect_to: str | None) -> AuthUser:
        raise not_configured()

    async def get_user(self, user_id: uuid.UUID) -> AuthUser | None:
        raise not_configured()

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None:
        raise not_configured()

    async def delete_user(self, user_id: uuid.UUID) -> None:
        raise not_configured()

    async def send_password_reset(self, email: str, redirect_to: str | None) -> None:
        raise not_configured()


def _user(data: dict[str, Any]) -> AuthUser:
    return AuthUser(
        id=uuid.UUID(str(data["id"])),
        email=str(data.get("email") or ""),
        confirmed=bool(data.get("email_confirmed_at") or data.get("confirmed_at")),
    )


class SupabaseAuthAdmin:
    def __init__(
        self,
        base_url: str,
        secret_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 15.0,
    ) -> None:
        self._base = base_url.rstrip("/") + "/auth/v1"
        self._headers = {
            "apikey": secret_key,
            "Authorization": f"Bearer {secret_key}",
            "Content-Type": "application/json",
        }
        self._transport = transport
        self._timeout = timeout_s

    async def _request(
        self, method: str, path: str, json: dict[str, Any] | None = None
    ) -> httpx.Response:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout, headers=self._headers
            ) as client:
                return await client.request(method, self._base + path, json=json)
        except httpx.HTTPError as exc:
            logger.warning("Auth admin request failed", extra={"error": type(exc).__name__})
            raise AppError(502, "UPSTREAM_ERROR", "Authentication service unreachable") from exc

    @staticmethod
    def _message(response: httpx.Response) -> str:
        try:
            body = response.json()
        except ValueError:
            return ""
        if isinstance(body, dict):
            for key in ("msg", "message", "error_description", "error"):
                if isinstance(body.get(key), str):
                    return str(body[key])
        return ""

    def _fail(self, response: httpx.Response, action: str) -> AppError:
        msg = self._message(response)
        logger.warning(
            "Auth admin call rejected",
            extra={"action": action, "status": response.status_code, "reason": msg[:200]},
        )
        if response.status_code in (400, 409, 422) and "already" in msg.lower():
            return AppError(409, "CONFLICT", "A login already exists for this email address")
        if response.status_code == 429:
            return AppError(429, "RATE_LIMITED", "Email sending limit reached; try again later")
        if response.status_code in (400, 422):
            return AppError(422, "VALIDATION_ERROR", msg or "Rejected by authentication service")
        return AppError(502, "UPSTREAM_ERROR", "Authentication service error")

    async def invite(self, email: str, redirect_to: str | None) -> AuthUser:
        path = "/invite"
        if redirect_to:
            path += "?" + str(httpx.QueryParams({"redirect_to": redirect_to}))
        response = await self._request("POST", path, {"email": email})
        if response.status_code >= 300:
            raise self._fail(response, "invite")
        return _user(response.json())

    async def get_user(self, user_id: uuid.UUID) -> AuthUser | None:
        response = await self._request("GET", f"/admin/users/{user_id}")
        if response.status_code == 404:
            return None
        if response.status_code >= 300:
            raise self._fail(response, "get_user")
        return _user(response.json())

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None:
        response = await self._request(
            "PUT",
            f"/admin/users/{user_id}",
            {"ban_duration": PERMANENT_BAN if banned else "none"},
        )
        if response.status_code >= 300:
            raise self._fail(response, "ban" if banned else "unban")

    async def delete_user(self, user_id: uuid.UUID) -> None:
        response = await self._request("DELETE", f"/admin/users/{user_id}")
        if response.status_code >= 300 and response.status_code != 404:
            raise self._fail(response, "delete_user")

    async def send_password_reset(self, email: str, redirect_to: str | None) -> None:
        path = "/recover"
        if redirect_to:
            path += "?" + str(httpx.QueryParams({"redirect_to": redirect_to}))
        response = await self._request("POST", path, {"email": email})
        if response.status_code >= 300:
            raise self._fail(response, "recover")


def build_auth_admin(settings: Settings) -> AuthAdmin:
    if settings.supabase_url and settings.supabase_secret_key:
        return SupabaseAuthAdmin(
            settings.supabase_url, settings.supabase_secret_key.get_secret_value()
        )
    return UnconfiguredAuthAdmin()
