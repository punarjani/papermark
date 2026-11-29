"""Phase 1 API tests: authentication, role guards, `/me`. Disposable PostgreSQL only."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from tests.conftest import ApiEnv, requires_db

pytestmark = [pytest.mark.db, requires_db]


async def audit_actions(api: ApiEnv, entity_id: uuid.UUID) -> list[str]:
    async with api.engine.connect() as conn:
        rows = await conn.execute(
            text("select action from public.audit_logs where entity_id = :id order by occurred_at"),
            {"id": entity_id},
        )
        return [r[0] for r in rows]


# ------------------------------------------------------------------------- authentication


async def test_me_requires_token(api: ApiEnv) -> None:
    r = await api.client.get("/api/v1/me")
    assert r.status_code == 401
    assert r.json()["error"]["code"] == "UNAUTHENTICATED"
    assert r.headers["www-authenticate"].startswith("Bearer")


@pytest.mark.parametrize(
    "header",
    ["Basic dXNlcjpwYXNz", "Bearer", "Bearer not.a.jwt", "bearer  "],
)
async def test_bad_authorization_header(api: ApiEnv, header: str) -> None:
    r = await api.client.get("/api/v1/me", headers={"Authorization": header})
    assert r.status_code == 401


async def test_expired_token(api: ApiEnv) -> None:
    user = await api.user("teacher")
    r = await api.client.get("/api/v1/me", headers=api.headers(user, expires_in=-300))
    assert r.status_code == 401
    assert r.json()["error"]["message"] == "Invalid or expired session"


async def test_wrong_audience(api: ApiEnv) -> None:
    user = await api.user("teacher")
    r = await api.client.get("/api/v1/me", headers=api.headers(user, overrides={"aud": "x"}))
    assert r.status_code == 401


async def test_foreign_signing_key(api: ApiEnv) -> None:
    user = await api.user("admin")
    r = await api.client.get(
        "/api/v1/me", headers=api.headers(user, key=api.keys.other_private_key)
    )
    assert r.status_code == 401


async def test_valid_login_without_profile_is_forbidden(api: ApiEnv) -> None:
    user = await api.user("teacher", with_profile=False)
    r = await api.client.get("/api/v1/me", headers=api.headers(user))
    assert r.status_code == 403
    assert "No PaperMark account" in r.json()["error"]["message"]


async def test_inactive_user_is_forbidden(api: ApiEnv) -> None:
    user = await api.user("teacher", active=False)
    r = await api.client.get("/api/v1/me", headers=api.headers(user))
    assert r.status_code == 403
    assert "deactivated" in r.json()["error"]["message"]


async def test_me_admin(api: ApiEnv) -> None:
    admin = await api.user("admin")
    r = await api.client.get("/api/v1/me", headers=api.headers(admin))
    assert r.status_code == 200
    body = r.json()
    assert body["id"] == str(admin.id)
    assert body["role"] == "admin"
    assert "teachers.manage" in body["permissions"]


async def test_me_teacher_and_session_start_audited(api: ApiEnv) -> None:
    teacher = await api.user("teacher")
    r = await api.client.get("/api/v1/me", headers=api.headers(teacher))
    assert r.status_code == 200
    assert r.json()["role"] == "teacher"
    assert "teachers.manage" not in r.json()["permissions"]
    assert r.json()["last_login_at"] is not None
    assert await audit_actions(api, teacher.id) == ["auth.session_start"]
    # A second request inside the window does not write another audit row.
    await api.client.get("/api/v1/me", headers=api.headers(teacher))
    assert await audit_actions(api, teacher.id) == ["auth.session_start"]


async def test_role_comes_from_profile_not_token(api: ApiEnv) -> None:
    teacher = await api.user("teacher")
    forged = api.headers(
        teacher,
        overrides={"user_metadata": {"role": "admin"}, "app_metadata": {"role": "admin"}},
    )
    assert (await api.client.get("/api/v1/me", headers=forged)).json()["role"] == "teacher"
    r = await api.client.get("/api/v1/teachers", headers=forged)
    assert r.status_code == 403


# ---------------------------------------------------------------------------- PATCH /me


async def test_update_me(api: ApiEnv) -> None:
    teacher = await api.user("teacher")
    r = await api.client.patch(
        "/api/v1/me",
        headers=api.headers(teacher),
        json={"full_name": "  Renamed   Teacher ", "phone": "+91 98765 43210"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["full_name"] == "Renamed Teacher"
    assert r.json()["phone"] == "+91 98765 43210"
    assert "profile.update" in await audit_actions(api, teacher.id)


@pytest.mark.parametrize(
    "body",
    [
        {"role": "admin"},
        {"is_active": False},
        {"email": "new@example.test"},
        {"department": "Physics"},
        {"full_name": ""},
        {"phone": "call me <script>"},
    ],
)
async def test_update_me_rejects_privileged_or_invalid_fields(
    api: ApiEnv, body: dict[str, Any]
) -> None:
    teacher = await api.user("teacher")
    r = await api.client.patch("/api/v1/me", headers=api.headers(teacher), json=body)
    assert r.status_code == 422
    me = (await api.client.get("/api/v1/me", headers=api.headers(teacher))).json()
    assert me["role"] == "teacher" and me["is_active"] is True


# ------------------------------------------------------------------------- role guards

ADMIN_ONLY = [
    ("GET", "/api/v1/teachers", None),
    ("POST", "/api/v1/teachers", {"email": "x@example.test", "full_name": "X"}),
    ("GET", f"/api/v1/teachers/{uuid.uuid4()}", None),
    ("PATCH", f"/api/v1/teachers/{uuid.uuid4()}", {"full_name": "X"}),
    ("POST", f"/api/v1/teachers/{uuid.uuid4()}:deactivate", None),
    ("POST", f"/api/v1/teachers/{uuid.uuid4()}:activate", None),
    ("POST", f"/api/v1/teachers/{uuid.uuid4()}:resend-invite", None),
]


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY)
async def test_teacher_cannot_use_admin_endpoints(
    api: ApiEnv, method: str, path: str, body: dict[str, Any] | None
) -> None:
    teacher = await api.user("teacher")
    r = await api.client.request(method, path, headers=api.headers(teacher), json=body)
    assert r.status_code == 403
    assert r.json()["error"]["code"] == "FORBIDDEN"
    assert api.auth_admin.calls == []


@pytest.mark.parametrize(("method", "path", "body"), ADMIN_ONLY)
async def test_anonymous_cannot_use_admin_endpoints(
    api: ApiEnv, method: str, path: str, body: dict[str, Any] | None
) -> None:
    r = await api.client.request(method, path, json=body)
    assert r.status_code == 401


async def test_csv_import_is_admin_only(api: ApiEnv) -> None:
    teacher = await api.user("teacher")
    r = await api.client.post(
        "/api/v1/teachers/import",
        headers={**api.headers(teacher), "Content-Type": "text/csv"},
        content=b"email,full_name\nx@example.test,X\n",
    )
    assert r.status_code == 403
