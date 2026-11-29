"""Load test of the autosave and upload paths (docs/05 Phase 11). Opt-in: LOAD_TEST=1.

Runs the real API in-process (ASGI) against the test database: N teachers save annotation
and mark batches concurrently, and an admin finalizes a burst of uploads. Reports latency
percentiles and asserts no errors and no lost or duplicated writes. Numbers measure the
application and database, not the network or Render's instance size.
"""

from __future__ import annotations

import asyncio
import os
import statistics
import time
import uuid
from typing import Any

import httpx
import pytest
from sqlalchemy import text

from app.main import create_app
from tests.conftest import ApiEnv, auth_settings, requires_db
from tests.integration.test_workspace_api import assigned, leaf_ids, open_, pen
from tests.support.flows import create_exam, upload_scripts

pytestmark = [
    pytest.mark.db,
    requires_db,
    pytest.mark.skipif(os.environ.get("LOAD_TEST") != "1", reason="set LOAD_TEST=1"),
]

TEACHERS = int(os.environ.get("LOAD_TEACHERS", "20"))
ROUNDS = int(os.environ.get("LOAD_ROUNDS", "10"))
UPLOADS = int(os.environ.get("LOAD_UPLOADS", "40"))


@pytest.fixture
async def api_unlimited(api: ApiEnv) -> Any:
    """Same environment, but rate limits off: the load generator is one client."""
    settings = auth_settings(
        database_url=api.app.state.settings.database_url.get_secret_value(), rate_limit_per_minute=0
    )
    app = create_app(
        settings, jwks_fetcher=api.keys.fetcher(), auth_admin=api.auth_admin, storage=api.storage
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test", timeout=60) as c:
            yield ApiEnv(
                app=app,
                client=c,
                keys=api.keys,
                auth_admin=api.auth_admin,
                engine=api.engine,
                storage=api.storage,
            )


def pct(values: list[float], p: float) -> float:
    s = sorted(values)
    return s[min(len(s) - 1, round(p / 100 * (len(s) - 1)))]


def report(name: str, samples: list[float]) -> str:
    return (
        f"{name}: n={len(samples)} p50={pct(samples, 50):.0f}ms p95={pct(samples, 95):.0f}ms "
        f"max={max(samples):.0f}ms mean={statistics.fmean(samples):.0f}ms"
    )


async def test_concurrent_autosave(api_unlimited: ApiEnv) -> None:
    api = api_unlimited
    admin_h = api.headers(await api.user("admin"))
    teachers: list[tuple[dict[str, str], dict[str, Any]]] = []
    for _ in range(TEACHERS):
        _, _, _, th, mine = await assigned(api, admin_h)
        teachers.append((th, await open_(api, th, mine[0]["id"])))
    latencies: list[float] = []
    errors: list[str] = []

    async def teacher(th: dict[str, str], b: dict[str, Any]) -> None:
        sid, version, q = b["session"]["id"], b["session"]["version"], leaf_ids(b)
        for i in range(ROUNDS):
            t0 = time.perf_counter()
            r = await api.client.put(
                f"/api/v1/sessions/{sid}/annotations:batch",
                headers={**th, "If-Match": str(version)},
                json={
                    "batch_id": str(uuid.uuid4()),
                    "upserts": [pen() for _ in range(5)],
                    "deletes": [],
                },
            )
            latencies.append((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                errors.append(r.text)
                return
            version = r.json()["version"]
            t0 = time.perf_counter()
            r = await api.client.put(
                f"/api/v1/sessions/{sid}/marks",
                headers={**th, "If-Match": str(version)},
                json={
                    "batch_id": str(uuid.uuid4()),
                    "marks": [{"exam_question_id": q["1"], "awarded_marks": str(i % 5)}],
                },
            )
            latencies.append((time.perf_counter() - t0) * 1000)
            if r.status_code != 200:
                errors.append(r.text)
                return
            version = r.json()["version"]

    started = time.perf_counter()
    await asyncio.gather(*(teacher(th, b) for th, b in teachers))
    wall = time.perf_counter() - started
    assert errors == []
    async with api.engine.connect() as conn:
        n = (
            await conn.execute(
                text(
                    "select count(*) from public.annotations "
                    "where session_id = any(:s) and deleted_at is null"
                ),
                {"s": [b["session"]["id"] for _, b in teachers]},
            )
        ).scalar()
    assert n == TEACHERS * ROUNDS * 5  # nothing lost, nothing duplicated
    print(
        "\n"
        + report(f"autosave ({TEACHERS} teachers x {ROUNDS} rounds x 2 requests)", latencies)
        + f" throughput={len(latencies) / wall:.1f} req/s"
    )


async def test_upload_burst(api_unlimited: ApiEnv) -> None:
    api = api_unlimited
    admin_h = api.headers(await api.user("admin"))
    exam_id = await create_exam(api, admin_h)
    t0 = time.perf_counter()
    subs = await upload_scripts(
        api, admin_h, exam_id, [f"L{uuid.uuid4().hex[:6]}{i}" for i in range(UPLOADS)]
    )
    wall = time.perf_counter() - t0
    assert len(subs) == UPLOADS
    listing = (
        await api.client.get(f"/api/v1/exams/{exam_id}/submissions?page_size=100", headers=admin_h)
    ).json()
    assert listing.get("counts", {}).get("ready") == UPLOADS, listing
    print(
        f"\nupload slots + direct upload + finalize: {UPLOADS} scripts in {wall:.1f}s "
        f"({wall / UPLOADS * 1000:.0f} ms/script, sequential finalize)"
    )
