"""Phase 7: job queue, evaluated-PDF generation, downloads and export (synthetic data)."""

from __future__ import annotations

import hashlib
import io
import json
import uuid
import zipfile
from datetime import UTC, datetime, timedelta
from typing import Any

import pymupdf
import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.db.session import Database, build_sessionmaker
from app.jobs import queue
from app.jobs.runner import JobRunner
from tests.conftest import ApiEnv, requires_db
from tests.integration.test_evaluation_api import evaluated, submit
from tests.integration.test_workspace_api import pen, put_batch

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


@pytest.fixture(autouse=True)
async def empty_queue(api: ApiEnv) -> None:
    """Jobs queued by other test modules belong to other (fake) storages: park them."""
    async with api.engine.begin() as conn:
        await conn.execute(
            text(
                "update public.jobs set status = 'cancelled' where status in ('queued', 'running')"
            )
        )


def runner(api: ApiEnv) -> JobRunner:
    db = Database(build_sessionmaker(api.engine))
    return JobRunner(db, api.storage, api.app.state.settings)


async def jobs_for(api: ApiEnv, submission_id: str) -> list[Any]:
    async with api.engine.connect() as conn:
        rows = await conn.execute(
            text(
                "select status, attempts, type, created_by from public.jobs "
                "where payload ->> 'submission_id' = :s order by created_at"
            ),
            {"s": submission_id},
        )
        return list(rows)


async def submitted(
    api: ApiEnv, admin_h: dict[str, str]
) -> tuple[str, str, dict[str, Any], dict[str, str], str]:
    exam_id, subs, _, th, _, (b,) = await evaluated(api, admin_h)
    r = await put_batch(api, th, b["session"]["id"], b["version"], [pen()])
    b["version"] = r.json()["version"]
    out = await submit(api, th, b)
    assert out.status_code == 200, out.text
    return exam_id, subs[0], b, th, out.json()["result_id"]


async def test_submit_queues_and_runner_generates_versioned_pdf(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam_id, sub_id, b, th, rid = await submitted(api, admin_h)
    jobs = await jobs_for(api, sub_id)
    assert [(j.status, j.type) for j in jobs] == [("queued", "generate_evaluated_pdf")]
    assert str(jobs[0].created_by) == b["session"]["teacher_id"]

    original_key = next(
        k for k in api.storage.objects if k[0] == "answer-scripts" and sub_id in k[1]
    )
    original_hash = hashlib.sha256(api.storage.objects[original_key]).hexdigest()

    assert await runner(api).run_until_idle() == 1
    key = ("evaluated-scripts", f"{exam_id}/{sub_id}/v1.pdf")
    assert key in api.storage.objects
    out = api.storage.objects[key]
    assert hashlib.sha256(out).hexdigest() != original_hash
    assert hashlib.sha256(api.storage.objects[original_key]).hexdigest() == original_hash
    with pymupdf.open(stream=out, filetype="pdf") as doc:
        assert doc.page_count == 3
        summary = doc[-1].get_text()
    assert "Provisional (under review)" in summary and "Total: 5.5 / 10" in summary
    assert [j.status for j in await jobs_for(api, sub_id)] == ["succeeded"]

    sub = (await api.client.get(f"/api/v1/submissions/{sub_id}", headers=admin_h)).json()
    r = await api.client.get(f"/api/v1/submissions/{sub_id}/evaluated-pdf-url", headers=admin_h)
    assert r.status_code == 200 and r.json()["version"] == 1, r.text
    assert sub["status"] == "under_review"
    # Teachers cannot download evaluated PDFs or manage jobs.
    assert (
        await api.client.get(f"/api/v1/submissions/{sub_id}/evaluated-pdf-url", headers=th)
    ).status_code == 403
    assert (await api.client.get("/api/v1/jobs", headers=th)).status_code == 403

    # Approval regenerates with the final marks as v2; v1 stays.
    r = await api.client.post(f"/api/v1/results/{rid}:approve", headers=admin_h)
    assert r.status_code == 204
    assert await runner(api).run_until_idle() == 1
    v2 = api.storage.objects[("evaluated-scripts", f"{exam_id}/{sub_id}/v2.pdf")]
    assert ("evaluated-scripts", f"{exam_id}/{sub_id}/v1.pdf") in api.storage.objects
    with pymupdf.open(stream=v2, filetype="pdf") as doc:
        assert "Final (approved)" in doc[-1].get_text()
    async with api.engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "select evaluated_pdf_version, final_total "
                    "from public.submissions where id = :s"
                ),
                {"s": sub_id},
            )
        ).one()
    assert row.evaluated_pdf_version == 2 and str(row.final_total) == "5.50"


async def test_export_zip_and_regenerate(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, sub_id, _, _, rid = await submitted(api, admin_h)
    await runner(api).run_until_idle()
    r = await api.client.get(f"/api/v1/exams/{exam_id}/evaluated-pdfs.zip", headers=admin_h)
    assert r.status_code == 404  # approved only by default, none approved yet
    r = await api.client.get(
        f"/api/v1/exams/{exam_id}/evaluated-pdfs.zip?approved_only=false", headers=admin_h
    )
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    names = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert len(names) == 1 and names[0].endswith(".pdf")

    r = await api.client.post(
        f"/api/v1/submissions/{sub_id}/evaluated-pdf:regenerate", headers=admin_h
    )
    assert r.status_code == 202
    r = await api.client.post(
        f"/api/v1/submissions/{sub_id}/evaluated-pdf:regenerate", headers=admin_h
    )
    assert r.status_code == 202
    queued = [j for j in await jobs_for(api, sub_id) if j.status == "queued"]
    assert len(queued) == 1  # deduplicated while queued
    assert rid


async def test_queue_retry_backoff_lease_and_permanent_failure(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    db = Database(build_sessionmaker(api.engine))
    calls: list[str] = []

    async def flaky(_db: Any, _s: Any, _st: Any, payload: dict[str, Any]) -> dict[str, Any]:
        calls.append(payload["n"])
        raise RuntimeError("boom")

    tag = uuid.uuid4().hex[:6]
    async with db.system_tx() as s:
        job_id = await queue.enqueue(s, "report_export", {"n": tag}, max_attempts=2)
    r = JobRunner(db, api.storage, api.app.state.settings, handlers={"report_export": flaky})
    assert await r.run_once() is True
    async with api.engine.connect() as conn:
        j = (
            await conn.execute(text("select * from public.jobs where id = :i"), {"i": job_id})
        ).one()
    assert j.status == "queued" and j.attempts == 1 and "boom" in j.last_error
    assert j.run_after > datetime.now(UTC) + timedelta(seconds=20)  # back-off
    assert await r.run_once() is False  # not due yet

    async with api.engine.begin() as conn:
        await conn.execute(
            text("update public.jobs set run_after = now() where id = :i"), {"i": job_id}
        )
    assert await r.run_once() is True
    async with api.engine.connect() as conn:
        j = (
            await conn.execute(text("select * from public.jobs where id = :i"), {"i": job_id})
        ).one()
    assert j.status == "failed" and j.attempts == 2 and j.finished_at is not None

    # Admin retry puts it back; cancel works only on queued jobs.
    r2 = await api.client.post(f"/api/v1/jobs/{job_id}:retry", headers=admin_h)
    assert r2.status_code == 200 and r2.json()["status"] == "queued" and r2.json()["attempts"] == 0
    assert (
        await api.client.post(f"/api/v1/jobs/{job_id}:retry", headers=admin_h)
    ).status_code == 409
    r2 = await api.client.post(f"/api/v1/jobs/{job_id}:cancel", headers=admin_h)
    assert r2.status_code == 200 and r2.json()["status"] == "cancelled"
    listing = (await api.client.get("/api/v1/jobs?type=report_export", headers=admin_h)).json()
    assert any(x["id"] == str(job_id) for x in listing)

    # Expired lease: a crashed worker's job is claimed again.
    async with db.system_tx() as s:
        lease_id = await queue.enqueue(s, "report_export", {"n": "lease"})
    async with db.system_tx() as s:
        claimed = await queue.claim(s, "w1", ["report_export"])
        assert claimed is not None and claimed.id == lease_id
    async with db.system_tx() as s:
        assert await queue.claim(s, "w2", ["report_export"]) is None
        later = datetime.now(UTC) + queue.LEASE + timedelta(seconds=1)
        again = await queue.claim(s, "w2", ["report_export"], now=later)
        assert again is not None and again.id == lease_id and again.attempts == 2


async def test_pdf_job_without_submitted_valuation_fails_permanently(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    db = Database(build_sessionmaker(api.engine))
    async with db.system_tx() as s:
        job_id = await queue.enqueue(
            s, "generate_evaluated_pdf", {"submission_id": str(uuid.uuid4())}
        )
    assert await runner(api).run_once() is True
    async with api.engine.connect() as conn:
        j = (
            await conn.execute(text("select * from public.jobs where id = :i"), {"i": job_id})
        ).one()
    assert j.status == "failed" and j.attempts == 1 and "not found" in j.last_error


async def test_teachers_cannot_queue_arbitrary_jobs(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, sub_id, b, _, _ = await submitted(api, admin_h)
    other = await api.user("teacher")
    for who, job_type, payload in (
        (other.id, "generate_evaluated_pdf", {"submission_id": sub_id}),  # not their script
        (uuid.UUID(b["session"]["teacher_id"]), "report_export", {}),  # type not allowed
    ):
        async with api.engine.connect() as conn:
            await conn.begin()
            await conn.execute(
                text("select set_config('request.jwt.claims', :c, true)"),
                {"c": json.dumps({"sub": str(who)})},
            )
            await conn.execute(text("set local role authenticated"))
            with pytest.raises(DBAPIError, match="job type not allowed"):
                await conn.execute(
                    text("select app.enqueue_job(:t, cast(:p as jsonb), null)"),
                    {"t": job_type, "p": json.dumps(payload)},
                )
    async with api.engine.connect() as conn:
        await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": str(other.id)})},
        )
        await conn.execute(text("set local role authenticated"))
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("insert into public.jobs (type) values ('report_export')"))
