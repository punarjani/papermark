"""Google OAuth (authorization code + PKCE + state), Classroom, Forms and Drive calls.

Least privilege: a connection is for ONE product, with only that product's read scopes plus
Drive read (to download the submitted PDFs). All calls are server-side; tokens never reach the
browser. `transport` is injectable so tests use recorded/mocked Google responses.
"""

from __future__ import annotations

import base64
import hashlib
import secrets
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.errors import AppError

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 - endpoint, not a secret
REVOKE_URL = "https://oauth2.googleapis.com/revoke"
USERINFO_URL = "https://openidconnect.googleapis.com/v1/userinfo"
CLASSROOM = "https://classroom.googleapis.com/v1"
FORMS = "https://forms.googleapis.com/v1"
DRIVE = "https://www.googleapis.com/drive/v3"

BASE_SCOPES = ["openid", "email", "https://www.googleapis.com/auth/drive.readonly"]
SCOPES: dict[str, list[str]] = {
    "google_classroom": [
        *BASE_SCOPES,
        "https://www.googleapis.com/auth/classroom.courses.readonly",
        "https://www.googleapis.com/auth/classroom.coursework.students.readonly",
        "https://www.googleapis.com/auth/classroom.rosters.readonly",
        "https://www.googleapis.com/auth/classroom.profile.emails",
    ],
    "google_forms": [
        *BASE_SCOPES,
        "https://www.googleapis.com/auth/forms.body.readonly",
        "https://www.googleapis.com/auth/forms.responses.readonly",
    ],
}


class GoogleError(Exception):
    """A Google call failed. `transient` errors are retried by the import job."""

    def __init__(self, message: str, *, transient: bool = False, status: int | None = None) -> None:
        super().__init__(message)
        self.transient = transient
        self.status = status


def new_state() -> str:
    return secrets.token_urlsafe(32)


def new_verifier() -> str:
    return secrets.token_urlsafe(64)[:96]


def challenge(verifier: str) -> str:
    digest = hashlib.sha256(verifier.encode()).digest()
    return base64.urlsafe_b64encode(digest).decode().rstrip("=")


def auth_url(client_id: str, redirect_uri: str, provider: str, state: str, verifier: str) -> str:
    return (
        AUTH_URL
        + "?"
        + urlencode(
            {
                "client_id": client_id,
                "redirect_uri": redirect_uri,
                "response_type": "code",
                "scope": " ".join(SCOPES[provider]),
                "access_type": "offline",
                "prompt": "consent",
                "include_granted_scopes": "false",
                "state": state,
                "code_challenge": challenge(verifier),
                "code_challenge_method": "S256",
            }
        )
    )


@dataclass(frozen=True)
class TokenSet:
    access_token: str
    refresh_token: str | None
    scopes: list[str]


class GoogleClient:
    def __init__(
        self,
        client_id: str,
        client_secret: str,
        redirect_uri: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 30.0,
    ) -> None:
        self.client_id = client_id
        self.client_secret = client_secret
        self.redirect_uri = redirect_uri
        self._transport = transport
        self._timeout = timeout_s

    def _http(self, token: str | None = None) -> httpx.AsyncClient:
        headers = {"Authorization": f"Bearer {token}"} if token else {}
        return httpx.AsyncClient(transport=self._transport, timeout=self._timeout, headers=headers)

    @staticmethod
    def _check(r: httpx.Response, what: str) -> dict[str, Any]:
        if r.status_code == 429 or r.status_code >= 500:
            raise GoogleError(
                f"Google {what} is unavailable (HTTP {r.status_code})",
                transient=True,
                status=r.status_code,
            )
        if r.status_code in (401, 403):
            raise GoogleError(
                f"Google refused {what}: access was revoked or not granted", status=r.status_code
            )
        if r.status_code == 404:
            raise GoogleError(f"Google {what} not found", status=404)
        if r.status_code >= 300:
            raise GoogleError(f"Google {what} failed (HTTP {r.status_code})", status=r.status_code)
        data = r.json()
        if not isinstance(data, dict):
            raise GoogleError(f"Unexpected Google {what} response")
        return data

    async def _request(self, method: str, url: str, what: str, **kw: Any) -> httpx.Response:
        try:
            async with self._http(kw.pop("token", None)) as c:
                return await c.request(method, url, **kw)
        except httpx.HTTPError as exc:
            raise GoogleError(f"Google {what} unreachable", transient=True) from exc

    # ---------------------------------------------------------------------------- OAuth

    async def exchange(self, code: str, verifier: str) -> TokenSet:
        r = await self._request(
            "POST",
            TOKEN_URL,
            "sign-in",
            data={
                "code": code,
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "redirect_uri": self.redirect_uri,
                "grant_type": "authorization_code",
                "code_verifier": verifier,
            },
        )
        d = self._check(r, "sign-in")
        return TokenSet(
            str(d["access_token"]), d.get("refresh_token"), str(d.get("scope", "")).split()
        )

    async def refresh(self, refresh_token: str) -> str:
        r = await self._request(
            "POST",
            TOKEN_URL,
            "token refresh",
            data={
                "client_id": self.client_id,
                "client_secret": self.client_secret,
                "refresh_token": refresh_token,
                "grant_type": "refresh_token",
            },
        )
        if r.status_code == 400 and "invalid_grant" in r.text:
            raise GoogleError("The Google connection was revoked; reconnect it", status=400)
        return str(self._check(r, "token refresh")["access_token"])

    async def revoke(self, token: str) -> None:
        r = await self._request("POST", REVOKE_URL, "revoke", data={"token": token})
        if r.status_code >= 500:
            raise GoogleError("Google revoke unavailable", transient=True)
        # 400 = already invalid: treat as revoked.

    async def email(self, access_token: str) -> str:
        d = self._check(
            await self._request("GET", USERINFO_URL, "account", token=access_token), "account"
        )
        email = d.get("email")
        if not isinstance(email, str) or not email:
            raise GoogleError("Google did not return the account email")
        return email.lower()

    # ------------------------------------------------------------------------- Classroom

    async def _paged(
        self, token: str, url: str, key: str, what: str, params: dict[str, Any]
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        page: str | None = None
        for _ in range(100):  # hard stop
            q = {**params, **({"pageToken": page} if page else {})}
            d = self._check(await self._request("GET", url, what, token=token, params=q), what)
            out.extend(x for x in d.get(key, []) if isinstance(x, dict))
            page = d.get("nextPageToken")
            if not page:
                break
        return out

    async def courses(self, token: str) -> list[dict[str, Any]]:
        return await self._paged(
            token,
            f"{CLASSROOM}/courses",
            "courses",
            "courses",
            {"teacherId": "me", "courseStates": "ACTIVE"},
        )

    async def coursework(self, token: str, course_id: str) -> list[dict[str, Any]]:
        return await self._paged(
            token, f"{CLASSROOM}/courses/{course_id}/courseWork", "courseWork", "coursework", {}
        )

    async def student_submissions(
        self, token: str, course_id: str, coursework_id: str
    ) -> list[dict[str, Any]]:
        return await self._paged(
            token,
            f"{CLASSROOM}/courses/{course_id}/courseWork/{coursework_id}/studentSubmissions",
            "studentSubmissions",
            "submissions",
            {"states": ["TURNED_IN", "RETURNED"]},
        )

    async def user_profile(self, token: str, user_id: str) -> dict[str, Any]:
        return self._check(
            await self._request(
                "GET", f"{CLASSROOM}/userProfiles/{user_id}", "student profile", token=token
            ),
            "student profile",
        )

    # ----------------------------------------------------------------------------- Forms

    async def form(self, token: str, form_id: str) -> dict[str, Any]:
        return self._check(
            await self._request("GET", f"{FORMS}/forms/{form_id}", "form", token=token), "form"
        )

    async def responses(self, token: str, form_id: str) -> list[dict[str, Any]]:
        return await self._paged(
            token, f"{FORMS}/forms/{form_id}/responses", "responses", "form responses", {}
        )

    # ----------------------------------------------------------------------------- Drive

    async def download_pdf(self, token: str, file_id: str, max_bytes: int) -> tuple[str, bytes]:
        meta = self._check(
            await self._request(
                "GET",
                f"{DRIVE}/files/{file_id}",
                "file",
                token=token,
                params={"fields": "id,name,mimeType,size", "supportsAllDrives": "true"},
            ),
            "file",
        )
        name = str(meta.get("name", file_id))
        if meta.get("mimeType") != "application/pdf":
            raise GoogleError(f"'{name}' is not a PDF")
        if int(meta.get("size", 0)) > max_bytes:
            raise GoogleError(f"'{name}' is larger than the upload limit")
        r = await self._request(
            "GET",
            f"{DRIVE}/files/{file_id}",
            "file download",
            token=token,
            params={"alt": "media", "supportsAllDrives": "true"},
        )
        if r.status_code >= 300:
            self._check(r, "file download")
        if len(r.content) > max_bytes:
            raise GoogleError(f"'{name}' is larger than the upload limit")
        return name, r.content


def require_config(settings: Any) -> tuple[str, str, str]:
    if not (
        settings.google_client_id and settings.google_client_secret and settings.google_redirect_uri
    ):
        raise AppError(503, "NOT_CONFIGURED", "Google integration is not configured on this server")
    if not settings.token_encryption_key:
        raise AppError(503, "NOT_CONFIGURED", "TOKEN_ENCRYPTION_KEY is not set on this server")
    return (
        str(settings.google_client_id),
        settings.google_client_secret.get_secret_value(),
        str(settings.google_redirect_uri),
    )
