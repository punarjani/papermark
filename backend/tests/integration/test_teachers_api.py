"""Phase 1 teacher management: invite, list, edit, deactivate/activate, resend, CSV import."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text

from app.integrations.supabase_auth import AuthUser, UnconfiguredAuthAdmin
from tests.conftest import ApiEnv, requires_db
from tests.support.db import unique_email

pytestmark = [pytest.mark.db, requires_db]


async def profile_row(api: ApiEnv, user_id: uuid.UUID) -> dict[str, Any] | None:
    async with api.engine.connect() as conn:
        row = (
            (
                await conn.execute(
                    text("select * from public.profiles where id = :id"), {"id": user_id}
                )
            )
            .mappings()
            .first()
        )
        return dict(row) if row else None


async def audit_rows(api: ApiEnv, entity_id: uuid.UUID) -> list[dict[str, Any]]:
    async with api.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "select action, actor_id, actor_role::text as actor_role, before, after, "
                "request_id from public.audit_logs where entity_id = :id order by occurred_at"
            ),
            {"id": entity_id},
        )
        return [dict(r) for r in rows.mappings()]


async def test_invite_teacher(api: ApiEnv) -> None:
    admin = await api.user("admin")
    email = unique_email("invitee")
    r = await api.client.post(
        "/api/v1/teachers",
        headers={**api.headers(admin), "X-Request-ID": "req-invite-0001"},
        json={
            "email": email.upper(),
            "full_name": "Synthetic   Invitee",
            "employee_code": f"E-{uuid.uuid4().hex[:6]}",
            "department": "Computer Science",
        },
    )
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["email"] == email  # normalised to lower case
    assert body["role"] == "teacher"
    assert body["full_name"] == "Synthetic Invitee"
    teacher_id = uuid.UUID(body["id"])

    invite = api.auth_admin.calls[0]
    assert invite[0] == "invite"
    assert invite[1]["email"] == email
    assert invite[1]["redirect_to"] == "http://localhost:5173/auth/set-password"

    audits = await audit_rows(api, teacher_id)
    assert [a["action"] for a in audits] == ["teacher.invite"]
    assert audits[0]["actor_id"] == admin.id
    assert audits[0]["actor_role"] == "admin"
    assert audits[0]["request_id"] == "req-invite-0001"
    assert "role" not in audits[0]["after"]


async def test_invite_duplicate_email_does_not_call_auth(api: ApiEnv) -> None:
    admin = await api.user("admin")
    existing = await api.user("teacher")
    r = await api.client.post(
        "/api/v1/teachers",
        headers=api.headers(admin),
        json={"email": existing.email, "full_name": "Again"},
    )
    assert r.status_code == 409
    assert api.auth_admin.calls == []


async def test_invite_duplicate_employee_code(api: ApiEnv) -> None:
    admin = await api.user("admin")
    code = f"E-{uuid.uuid4().hex[:6]}"
    await api.user("teacher", employee_code=code)
    r = await api.client.post(
        "/api/v1/teachers",
        headers=api.headers(admin),
        json={"email": unique_email(), "full_name": "X", "employee_code": code},
    )
    assert r.status_code == 409
    assert r.json()["error"]["details"][0]["field"] == "employee_code"


async def test_invite_compensates_when_profile_insert_fails(api: ApiEnv) -> None:
    """If the profile cannot be stored, the new login is deleted again."""
    admin = await api.user("admin")
    clash = await api.user("teacher")
    api.auth_admin.force_invite_id = clash.id  # profile PK already taken
    r = await api.client.post(
        "/api/v1/teachers",
        headers=api.headers(admin),
        json={"email": unique_email(), "full_name": "Clash"},
    )
    assert r.status_code == 409
    assert api.auth_admin.call_names() == ["invite", "delete_user"]


@pytest.mark.parametrize(
    "body",
    [
        {"email": "not-an-email", "full_name": "X"},
        {"email": "a@example.test", "full_name": "   "},
        {"email": "a@example.test", "full_name": "X", "role": "admin"},
        {"email": "a@example.test", "full_name": "X" * 201},
        {"email": "a@example.test"},
    ],
)
async def test_invite_validation(api: ApiEnv, body: dict[str, Any]) -> None:
    admin = await api.user("admin")
    r = await api.client.post("/api/v1/teachers", headers=api.headers(admin), json=body)
    assert r.status_code == 422
    assert api.auth_admin.calls == []


async def test_invite_without_secret_key_is_503(api: ApiEnv) -> None:
    admin = await api.user("admin")
    api.app.state.auth_admin = UnconfiguredAuthAdmin()
    r = await api.client.post(
        "/api/v1/teachers",
        headers=api.headers(admin),
        json={"email": unique_email(), "full_name": "X"},
    )
    assert r.status_code == 503
    assert r.json()["error"]["code"] == "NOT_CONFIGURED"


async def test_list_filter_sort_paginate(api: ApiEnv) -> None:
    admin = await api.user("admin")
    tag = uuid.uuid4().hex[:8]
    names = [f"{tag} Charlie", f"{tag} alpha", f"{tag} Bravo"]
    for n in names:
        await api.user("teacher", full_name=n)
    await api.user("teacher", full_name=f"{tag} Delta", active=False)
    h = api.headers(admin)

    r = await api.client.get(f"/api/v1/teachers?q={tag}&is_active=true&sort=full_name", headers=h)
    assert r.status_code == 200
    body = r.json()
    assert body["total"] == 3
    assert [t["full_name"] for t in body["items"]] == [
        f"{tag} alpha",
        f"{tag} Bravo",
        f"{tag} Charlie",
    ]

    r = await api.client.get(
        f"/api/v1/teachers?q={tag}&page=2&page_size=2&sort=-full_name", headers=h
    )
    body = r.json()
    assert body["total"] == 4 and body["page"] == 2
    # Descending, case-insensitive: Delta, Charlie | Bravo, alpha
    assert [t["full_name"] for t in body["items"]] == [f"{tag} Bravo", f"{tag} alpha"]

    r = await api.client.get(f"/api/v1/teachers?q={tag}&is_active=false", headers=h)
    assert [t["full_name"] for t in r.json()["items"]] == [f"{tag} Delta"]


async def test_list_excludes_admins_and_rejects_bad_sort(api: ApiEnv) -> None:
    admin = await api.user("admin", full_name=f"Admin {uuid.uuid4().hex}")
    h = api.headers(admin)
    r = await api.client.get(f"/api/v1/teachers?q={admin.full_name}", headers=h)
    assert r.json()["total"] == 0
    r = await api.client.get("/api/v1/teachers?sort=password", headers=h)
    assert r.status_code == 422
    r = await api.client.get("/api/v1/teachers?page_size=1000", headers=h)
    assert r.status_code == 422


async def test_like_wildcards_are_escaped(api: ApiEnv) -> None:
    admin = await api.user("admin")
    r = await api.client.get("/api/v1/teachers?q=%25", headers=api.headers(admin))
    assert r.status_code == 200
    assert all("%" in t["full_name"] or "%" in t["email"] for t in r.json()["items"])


async def test_get_and_update_teacher(api: ApiEnv) -> None:
    admin = await api.user("admin")
    teacher = await api.user("teacher")
    h = api.headers(admin)
    r = await api.client.get(f"/api/v1/teachers/{teacher.id}", headers=h)
    assert r.status_code == 200 and r.json()["email"] == teacher.email

    r = await api.client.patch(
        f"/api/v1/teachers/{teacher.id}",
        headers=h,
        json={"department": " Mathematics ", "employee_code": f"M-{uuid.uuid4().hex[:5]}"},
    )
    assert r.status_code == 200, r.text
    assert r.json()["department"] == "Mathematics"
    audits = await audit_rows(api, teacher.id)
    assert audits[-1]["action"] == "teacher.update"
    assert audits[-1]["before"] == {"department": None, "employee_code": None}


async def test_teacher_endpoints_do_not_reach_admin_profiles(api: ApiEnv) -> None:
    admin = await api.user("admin")
    other_admin = await api.user("admin")
    h = api.headers(admin)
    assert (
        await api.client.get(f"/api/v1/teachers/{other_admin.id}", headers=h)
    ).status_code == 404
    r = await api.client.patch(
        f"/api/v1/teachers/{other_admin.id}", headers=h, json={"full_name": "X"}
    )
    assert r.status_code == 404
    r = await api.client.post(f"/api/v1/teachers/{other_admin.id}:deactivate", headers=h)
    assert r.status_code == 404
    assert (await profile_row(api, other_admin.id))["is_active"] is True  # type: ignore[index]


async def test_unknown_teacher_404(api: ApiEnv) -> None:
    admin = await api.user("admin")
    r = await api.client.get(f"/api/v1/teachers/{uuid.uuid4()}", headers=api.headers(admin))
    assert r.status_code == 404


async def test_deactivate_blocks_access_and_activate_restores(api: ApiEnv) -> None:
    admin = await api.user("admin")
    teacher = await api.user("teacher")
    th = api.headers(teacher)
    assert (await api.client.get("/api/v1/me", headers=th)).status_code == 200

    r = await api.client.post(
        f"/api/v1/teachers/{teacher.id}:deactivate", headers=api.headers(admin)
    )
    assert r.status_code == 200
    assert r.json()["auth_sync"] == "ok"
    assert r.json()["teacher"]["is_active"] is False
    assert teacher.id in api.auth_admin.banned
    # The still-valid access token is refused immediately.
    assert (await api.client.get("/api/v1/me", headers=th)).status_code == 403

    r = await api.client.post(f"/api/v1/teachers/{teacher.id}:activate", headers=api.headers(admin))
    assert r.status_code == 200 and r.json()["teacher"]["is_active"] is True
    assert teacher.id not in api.auth_admin.banned
    assert (await api.client.get("/api/v1/me", headers=th)).status_code == 200
    actions = [a["action"] for a in await audit_rows(api, teacher.id)]
    assert "teacher.deactivate" in actions and "teacher.activate" in actions


async def test_deactivate_reports_failed_ban_but_keeps_db_change(api: ApiEnv) -> None:
    admin = await api.user("admin")
    teacher = await api.user("teacher")
    api.auth_admin.fail_ban = True
    r = await api.client.post(
        f"/api/v1/teachers/{teacher.id}:deactivate", headers=api.headers(admin)
    )
    assert r.status_code == 200
    assert r.json()["auth_sync"] == "failed"
    assert "retry" in r.json()["message"]
    assert (await profile_row(api, teacher.id))["is_active"] is False  # type: ignore[index]


async def test_resend_invite_unconfirmed_and_confirmed(api: ApiEnv) -> None:
    admin = await api.user("admin")
    teacher = await api.user("teacher")
    api.auth_admin.users[teacher.id] = AuthUser(id=teacher.id, email=teacher.email, confirmed=False)
    r = await api.client.post(
        f"/api/v1/teachers/{teacher.id}:resend-invite", headers=api.headers(admin)
    )
    assert r.status_code == 200 and "sent again" in r.json()["message"]
    assert api.auth_admin.call_names()[-1] == "invite"

    api.auth_admin.users[teacher.id] = AuthUser(id=teacher.id, email=teacher.email, confirmed=True)
    r = await api.client.post(
        f"/api/v1/teachers/{teacher.id}:resend-invite", headers=api.headers(admin)
    )
    assert r.status_code == 200 and "password reset" in r.json()["message"]
    assert api.auth_admin.call_names()[-1] == "recover"


async def test_resend_invite_inactive_teacher(api: ApiEnv) -> None:
    admin = await api.user("admin")
    teacher = await api.user("teacher", active=False)
    r = await api.client.post(
        f"/api/v1/teachers/{teacher.id}:resend-invite", headers=api.headers(admin)
    )
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE"


# ----------------------------------------------------------------------------- CSV import


def csv_body(*lines: str) -> bytes:
    return ("\n".join(lines) + "\n").encode()


async def test_csv_import_dry_run_then_real(api: ApiEnv) -> None:
    admin = await api.user("admin")
    existing = await api.user("teacher")
    a, b = unique_email("csv"), unique_email("csv")
    body = csv_body(
        "email,full_name,department,employee_code",
        f"{a},CSV Teacher A,Physics,",
        f"{b},CSV Teacher B,,",
        f"{a},Duplicate In File,,",
        "broken-email,Bad Row,,",
        f"{existing.email},Already There,,",
        ",,,",
    )
    headers = {**api.headers(admin), "Content-Type": "text/csv"}

    r = await api.client.post("/api/v1/teachers/import?dry_run=true", headers=headers, content=body)
    assert r.status_code == 200, r.text
    result = r.json()
    assert result["dry_run"] is True
    assert (result["total_rows"], result["valid"], result["skipped"], result["errors"]) == (
        5,
        2,
        1,
        2,
    )
    assert api.auth_admin.calls == []

    r = await api.client.post(
        "/api/v1/teachers/import?dry_run=false", headers=headers, content=body
    )
    result = r.json()
    assert (result["created"], result["skipped"], result["errors"]) == (2, 1, 2)
    statuses = {row["row"]: row["status"] for row in result["rows"]}
    assert statuses == {2: "created", 3: "created", 4: "error", 5: "error", 6: "skipped"}
    assert api.auth_admin.call_names() == ["invite", "invite"]


@pytest.mark.parametrize(
    ("content_type", "body", "status"),
    [
        ("application/json", b'{"email": "x"}', 415),
        ("text/csv", b"name,mail\nx,y\n", 422),
        ("text/csv", b"email,full_name,password\nx@example.test,X,secret\n", 422),
        ("text/csv", b"email,full_name\n", 422),
        ("text/csv", b"\xff\xfe\x00bad", 422),
        ("text/csv", b"email,full_name\n" + b"a@example.test,A\n" * 600, 413),
    ],
)
async def test_csv_import_rejections(
    api: ApiEnv, content_type: str, body: bytes, status: int
) -> None:
    admin = await api.user("admin")
    r = await api.client.post(
        "/api/v1/teachers/import",
        headers={**api.headers(admin), "Content-Type": content_type},
        content=body,
    )
    assert r.status_code == status, r.text


async def test_csv_real_import_is_capped(api: ApiEnv) -> None:
    admin = await api.user("admin")
    body = csv_body("email,full_name", *(f"{unique_email('cap')},Cap {i}" for i in range(101)))
    headers = {**api.headers(admin), "Content-Type": "text/csv"}
    url = "/api/v1/teachers/import"
    r = await api.client.post(f"{url}?dry_run=true", headers=headers, content=body)
    assert r.status_code == 200 and r.json()["valid"] == 101
    r = await api.client.post(f"{url}?dry_run=false", headers=headers, content=body)
    assert r.status_code == 413
    assert api.auth_admin.calls == []
