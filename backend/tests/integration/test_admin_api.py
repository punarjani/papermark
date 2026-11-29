"""Phase 11: audit-log viewer and export, settings, rate limits."""

from __future__ import annotations

import csv
import io
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.main import create_app
from tests.conftest import ApiEnv, auth_settings, requires_db
from tests.support.flows import create_exam

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin(api: ApiEnv) -> Any:
    return await api.user("admin")


async def test_audit_viewer_filters_pages_and_exports(api: ApiEnv, admin: Any) -> None:
    h = api.headers(admin)
    exam_id = await create_exam(api, h)
    page = (await api.client.get(f"/api/v1/audit-logs?exam_id={exam_id}", headers=h)).json()
    actions = [e["action"] for e in page["items"]]
    assert "exam.create" in actions and "exam.publish" in actions
    assert all(e["exam_id"] == exam_id for e in page["items"])
    assert page["items"][0]["actor_name"] == admin.full_name

    one = (await api.client.get(f"/api/v1/audit-logs?exam_id={exam_id}&limit=1", headers=h)).json()
    assert len(one["items"]) == 1 and one["next_before"]
    two = (
        await api.client.get(
            f"/api/v1/audit-logs?exam_id={exam_id}&limit=1&before={one['next_before']}", headers=h
        )
    ).json()
    assert two["items"][0]["id"] != one["items"][0]["id"]
    prefixed = (
        await api.client.get(f"/api/v1/audit-logs?exam_id={exam_id}&action=exam.pub", headers=h)
    ).json()
    assert {e["action"] for e in prefixed["items"]} == {"exam.publish"}

    r = await api.client.get(f"/api/v1/audit-logs/export?exam_id={exam_id}", headers=h)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    rows = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert rows[0][:4] == ["occurred_at", "actor", "actor_role", "action"] and len(rows) >= 3
    latest = (
        await api.client.get("/api/v1/audit-logs?action=audit.export&limit=1", headers=h)
    ).json()
    assert latest["items"][0]["actor_id"] == str(admin.id)

    th = api.headers(await api.user("teacher"))
    assert (await api.client.get("/api/v1/audit-logs", headers=th)).status_code == 403
    assert (await api.client.get("/api/v1/audit-logs/export", headers=th)).status_code == 403
    # Still append-only for administrators.
    async with api.engine.connect() as conn:
        await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": f'{{"sub": "{admin.id}"}}'},
        )
        await conn.execute(text("set local role authenticated"))
        with pytest.raises(Exception, match=r"permission denied|append-only"):
            await conn.execute(text("delete from public.audit_logs"))


async def test_settings_allow_list_and_validation(api: ApiEnv, admin: Any) -> None:
    h = api.headers(admin)
    s = (await api.client.get("/api/v1/settings", headers=h)).json()
    assert s["retention_years"] == 7 or isinstance(s["retention_years"], int)
    assert "ai.allowed_providers" in s
    r = await api.client.patch(
        "/api/v1/settings",
        headers=h,
        json={"institution_name": "Synthetic College", "retention_years": 10},
    )
    assert (
        r.status_code == 200
        and r.json()["institution_name"] == "Synthetic College"
        and r.json()["retention_years"] == 10
    )
    for bad in ({"retention_years": 0}, {"support_email": "nope"}, {"secret_key": "x"}, {}):
        assert (
            await api.client.patch("/api/v1/settings", headers=h, json=bad)
        ).status_code == 422, bad
    th = api.headers(await api.user("teacher"))
    assert (
        await api.client.patch("/api/v1/settings", headers=th, json={"retention_years": 3})
    ).status_code == 403
    audit = (
        await api.client.get("/api/v1/audit-logs?action=settings.update&limit=1", headers=h)
    ).json()
    assert audit["items"][0]["after"] == {
        "institution_name": "Synthetic College",
        "retention_years": 10,
    }


async def test_rate_limits_answer_429_with_cors(api: ApiEnv, admin: Any) -> None:
    settings = auth_settings(
        database_url=api.app.state.settings.database_url.get_secret_value(),
        rate_limit_per_minute=5,
        cors_origins=["https://app.example.test"],
    )
    app = create_app(settings, jwks_fetcher=api.keys.fetcher(), storage=api.storage)
    async with app.router.lifespan_context(app):
        async with httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url="http://test"
        ) as c:
            h = {**api.headers(admin), "Origin": "https://app.example.test"}
            codes = [(await c.get("/api/v1/me", headers=h)).status_code for _ in range(6)]
            assert codes[:5] == [200] * 5 and codes[5] == 429
            r = await c.get("/api/v1/me", headers=h)
            assert r.status_code == 429 and int(r.headers["retry-after"]) >= 1
            assert r.json()["error"]["code"] == "RATE_LIMITED"
            assert r.headers["access-control-allow-origin"] == "https://app.example.test"
            assert r.headers["x-request-id"]
            # Health is never limited; another session has its own budget.
            health = [(await c.get("/api/v1/health")).status_code for _ in range(10)]
            assert set(health) == {200}
            other = api.headers(await api.user("teacher"))
            assert (await c.get("/api/v1/me", headers=other)).status_code == 200


def test_signed_url_and_ai_limits_are_tighter() -> None:
    from app.core.ratelimit import default_rules

    rules = {r.name: r for r in default_rules("/api/v1")}
    assert rules["signed_url"].limit == 30 and rules["ai"].limit == 10 and rules["api"].limit == 120
    assert rules["signed_url"].pattern.match("/api/v1/submissions/abc/file-url")
    assert rules["signed_url"].pattern.match("/api/v1/assignments/abc/session")
    assert rules["ai"].pattern.match("/api/v1/submissions/abc/ai-evaluations")
    assert not rules["signed_url"].pattern.match("/api/v1/results/abc/marks")
