"""Phase 6: validate, submit, freeze, reopen; admin review, correction, approval (synthetic)."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.conftest import ApiEnv, requires_db
from tests.integration.test_workspace_api import assigned, leaf_ids, open_, pen, put_batch

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


async def put_marks(
    api: ApiEnv, th: dict[str, str], sid: str, version: int, marks: list[dict[str, Any]]
) -> Any:
    return await api.client.put(
        f"/api/v1/sessions/{sid}/marks",
        headers={**th, "If-Match": str(version)},
        json={"batch_id": str(uuid.uuid4()), "marks": marks},
    )


async def evaluated(
    api: ApiEnv, admin_h: dict[str, str], n: int = 1
) -> tuple[str, list[str], Any, dict[str, str], list[dict[str, Any]], list[dict[str, Any]]]:
    """n scripts assigned to one teacher, each opened and fully marked (not yet submitted)."""
    exam_id, subs, teacher, th, mine = await assigned(api, admin_h, n)
    bundles = []
    for a in mine:
        b = await open_(api, th, a["id"])
        q = leaf_ids(b)
        r = await put_marks(
            api,
            th,
            b["session"]["id"],
            b["session"]["version"],
            [
                {"exam_question_id": q["1"], "awarded_marks": "3.5"},
                {"exam_question_id": q["2a"], "awarded_marks": "2"},
                {"exam_question_id": q["2b"], "not_attempted": True},
            ],
        )
        assert r.status_code == 200, r.text
        bundles.append({**b, "q": q, "version": r.json()["version"]})
    return exam_id, subs, teacher, th, mine, bundles


async def submit(api: ApiEnv, th: dict[str, str], b: dict[str, Any]) -> Any:
    return await api.client.post(
        f"/api/v1/sessions/{b['session']['id']}:submit",
        headers={**th, "If-Match": str(b["version"])},
    )


async def scalar(api: ApiEnv, sql: str, **params: Any) -> Any:
    async with api.engine.connect() as conn:
        return (await conn.execute(text(sql), params)).scalar()


# ---------------------------------------------------------------------- validate / submit


async def test_validate_and_submit_rules(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, subs, _, th, mine = await assigned(api, admin_h)
    b = await open_(api, th, mine[0]["id"])
    sid, q = b["session"]["id"], leaf_ids(b)

    r = await api.client.post(f"/api/v1/sessions/{sid}:validate", headers=th)
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is False
    assert {p["number"] for p in body["problems"]} == {"1", "2a", "2b"}

    r = await put_marks(api, th, sid, 1, [{"exam_question_id": q["1"], "awarded_marks": "4"}])
    version = r.json()["version"]
    r = await api.client.post(f"/api/v1/sessions/{sid}:submit", headers=th)
    assert r.status_code == 422 and r.json()["error"]["code"] == "SUBMIT_INCOMPLETE"
    assert {d["message"].split()[1] for d in r.json()["error"]["details"]} == {"2a", "2b"}

    r = await put_marks(
        api,
        th,
        sid,
        version,
        [
            {"exam_question_id": q["2a"], "awarded_marks": "1.5"},
            {"exam_question_id": q["2b"], "not_attempted": True},
        ],
    )
    version = r.json()["version"]
    r = await api.client.post(f"/api/v1/sessions/{sid}:validate", headers=th)
    assert r.json()["ok"] is True and r.json()["totals"]["overall"] == "5.50"

    # Stale version: the teacher must submit what they see.
    r = await api.client.post(
        f"/api/v1/sessions/{sid}:submit", headers={**th, "If-Match": str(version - 1)}
    )
    assert r.status_code == 409

    r = await api.client.post(
        f"/api/v1/sessions/{sid}:submit", headers={**th, "If-Match": str(version)}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["session"]["status"] == "submitted" and out["totals"]["overall"] == "5.50"

    mine = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
    assert mine[0]["status"] == "submitted"
    sub = (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=admin_h)).json()
    assert sub["status"] == "under_review"
    assert (
        await scalar(
            api,
            "select count(*) from public.bundles where status = 'completed' "
            "and id = (select bundle_id from public.paper_assignments where id = :a)",
            a=mine[0]["id"],
        )
    ) == 1

    result = (await api.client.get(f"/api/v1/results/{out['result_id']}", headers=admin_h)).json()
    assert result["status"] == "pending_review" and result["method"] == "single_valuation"
    assert result["total"] == "5.50"
    marks = {m["number"]: m for m in result["marks"]}
    assert marks["1"]["awarded_marks"] == "4.00" and marks["2b"]["not_attempted"] is True
    assert result["file_url"] and len(result["pages"]) == 2
    assert (
        await scalar(
            api,
            "select count(*) from public.audit_logs where action = 'session.submit' "
            "and entity_id = :s",
            s=sid,
        )
        == 1
    )

    # Submitting twice is refused.
    r = await api.client.post(f"/api/v1/sessions/{sid}:submit", headers=th)
    assert r.status_code == 409


async def test_submitted_session_is_read_only(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, _, (b,) = await evaluated(api, admin_h)
    sid = b["session"]["id"]
    r = await put_batch(api, th, sid, b["version"], [pen()])
    assert r.status_code == 200
    a_version = r.json()["version"]
    b["version"] = a_version
    assert (await submit(api, th, b)).status_code == 200
    after = a_version + 1

    assert (await put_batch(api, th, sid, after, [pen()])).status_code == 409
    r = await put_marks(
        api, th, sid, after, [{"exam_question_id": b["q"]["1"], "awarded_marks": "1"}]
    )
    assert r.status_code == 409
    assert (
        await api.client.post(f"/api/v1/sessions/{sid}:validate", headers=th)
    ).status_code == 409
    reopened = await open_(api, th, b["session"]["assignment_id"])
    assert reopened["read_only"] is True

    # Database trigger, outside the API: marks of a submitted session cannot change.
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="submitted or withdrawn"):
            await conn.execute(
                text("update public.question_marks set awarded_marks = 0 where session_id = :s"),
                {"s": sid},
            )


async def test_teacher_isolation_and_roles(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, _, (b,) = await evaluated(api, admin_h)
    other = api.headers(await api.user("teacher"))
    sid = b["session"]["id"]
    for path in (":validate", ":submit"):
        r = await api.client.post(f"/api/v1/sessions/{sid}{path}", headers=other)
        assert r.status_code == 404
    r = await submit(api, th, b)
    rid = r.json()["result_id"]
    # Teachers never reach results or admin actions.
    for method, path in (
        ("get", f"/api/v1/results/{rid}"),
        ("post", f"/api/v1/results/{rid}:approve"),
        ("post", f"/api/v1/sessions/{sid}:reopen"),
    ):
        r = await api.client.request(method, path, headers=th, json={"reason": "x"})
        assert r.status_code == 403, path
    # Admins cannot submit a teacher's valuation.
    assert (
        await api.client.post(f"/api/v1/sessions/{sid}:submit", headers=admin_h)
    ).status_code == 403

    # Database level: a teacher sees no results and cannot create one.
    teacher_id = b["session"]["teacher_id"]
    async with api.engine.connect() as conn:
        await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": teacher_id})},
        )
        await conn.execute(text("set local role authenticated"))
        n = (await conn.execute(text("select count(*) from public.submission_results"))).scalar()
        assert n == 0
        res = await conn.execute(
            text("update public.submission_results set total = 0 where id = :r"), {"r": rid}
        )
        assert res.rowcount == 0  # invisible under RLS
        with pytest.raises(DBAPIError, match="row-level security"):
            await conn.execute(
                text(
                    "insert into public.submission_results (submission_id, source_session_id, "
                    "total) values (:sub, :s, 10)"
                ),
                {"sub": b["session"]["submission_id"], "s": sid},
            )


# --------------------------------------------------------------------- review / approval


async def test_correction_requires_reason_and_keeps_teacher_valuation(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    _, _, _, th, _, (b,) = await evaluated(api, admin_h)
    rid = (await submit(api, th, b)).json()["result_id"]
    q = b["q"]
    result = (await api.client.get(f"/api/v1/results/{rid}", headers=admin_h)).json()
    version = result["version"]

    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(version)},
        json={
            "marks": [{"exam_question_id": q["1"], "awarded_marks": "4", "correction_reason": " "}]
        },
    )
    assert r.status_code == 422
    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(version)},
        json={
            "marks": [
                {"exam_question_id": q["1"], "awarded_marks": "5", "correction_reason": "re-check"}
            ]
        },
    )
    assert r.status_code == 422  # above the maximum of 4
    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers=admin_h,
        json={
            "marks": [{"exam_question_id": q["1"], "awarded_marks": "4", "correction_reason": "x"}]
        },
    )
    assert r.status_code == 428

    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(version)},
        json={
            "marks": [
                {
                    "exam_question_id": q["1"],
                    "awarded_marks": "4",
                    "correction_reason": "Step 3 was correct; teacher missed it",
                }
            ]
        },
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["total"] == "6.00" and out["method"] == "admin_corrected"
    assert out["version"] == version + 1
    m1 = next(m for m in out["marks"] if m["number"] == "1")
    assert m1["awarded_marks"] == "4.00" and m1["source"] == "admin_correction"
    assert m1["teacher_awarded"] == "3.50"  # the teacher's valuation is untouched
    assert any(h["reason"] == "Step 3 was correct; teacher missed it" for h in out["history"])
    teacher_marks = (
        await api.client.get(f"/api/v1/sessions/{b['session']['id']}/marks", headers=admin_h)
    ).json()
    assert teacher_marks["totals"]["overall"] == "5.50"
    assert (
        await scalar(
            api,
            "select count(*) from public.audit_logs where action = 'result.correct' "
            "and entity_id = :r",
            r=rid,
        )
        == 1
    )

    # Stale version → conflict.
    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(version)},
        json={
            "marks": [{"exam_question_id": q["2a"], "awarded_marks": "3", "correction_reason": "x"}]
        },
    )
    assert r.status_code == 409

    # Database: a correction without a reason is refused.
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="correction_reason"):
            await conn.execute(
                text(
                    "update public.result_question_marks set source = 'admin_correction', "
                    "correction_reason = null where result_id = :r"
                ),
                {"r": rid},
            )


async def test_approve_freezes_result_and_reopen(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, subs, _, th, _, (b,) = await evaluated(api, admin_h)
    rid = (await submit(api, th, b)).json()["result_id"]
    r = await api.client.post(f"/api/v1/results/{rid}:approve", headers=admin_h)
    assert r.status_code == 204
    sub = (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=admin_h)).json()
    assert sub["status"] == "approved"
    result = (await api.client.get(f"/api/v1/results/{rid}", headers=admin_h)).json()
    assert result["status"] == "approved" and result["approved_at"]

    # Approved is read-only: API and database.
    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(result["version"])},
        json={
            "marks": [
                {"exam_question_id": b["q"]["1"], "awarded_marks": "1", "correction_reason": "x"}
            ]
        },
    )
    assert r.status_code == 409
    for sql in (
        "update public.submission_results set total = 0 where id = :r",
        "update public.result_question_marks set awarded_marks = 0 where result_id = :r",
    ):
        async with api.engine.connect() as conn:
            with pytest.raises(DBAPIError, match="approved result is read-only"):
                await conn.execute(text(sql), {"r": rid})
    # Reopening the teacher's session is refused while the result is approved.
    r = await api.client.post(
        f"/api/v1/sessions/{b['session']['id']}:reopen", headers=admin_h, json={"reason": "recheck"}
    )
    assert r.status_code == 409

    r = await api.client.post(
        f"/api/v1/results/{rid}:reopen", headers=admin_h, json={"reason": " "}
    )
    assert r.status_code == 422
    r = await api.client.post(
        f"/api/v1/results/{rid}:reopen", headers=admin_h, json={"reason": "Student appeal"}
    )
    assert r.status_code == 204
    result = (await api.client.get(f"/api/v1/results/{rid}", headers=admin_h)).json()
    assert result["status"] == "pending_review" and result["approved_at"] is None
    sub = (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=admin_h)).json()
    assert sub["status"] == "under_review"


async def test_reopen_session_and_resubmit(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine, (b,) = await evaluated(api, admin_h)
    rid = (await submit(api, th, b)).json()["result_id"]
    result = (await api.client.get(f"/api/v1/results/{rid}", headers=admin_h)).json()
    r = await api.client.put(
        f"/api/v1/results/{rid}/marks",
        headers={**admin_h, "If-Match": str(result["version"])},
        json={
            "marks": [
                {"exam_question_id": b["q"]["2a"], "awarded_marks": "3", "correction_reason": "x"}
            ]
        },
    )
    assert r.status_code == 200
    sid = b["session"]["id"]
    r = await api.client.post(f"/api/v1/sessions/{sid}:reopen", headers=admin_h, json={})
    assert r.status_code == 422
    r = await api.client.post(
        f"/api/v1/sessions/{sid}:reopen",
        headers=admin_h,
        json={"reason": "Question 2 unmarked page"},
    )
    assert r.status_code == 200 and r.json()["status"] == "reopened"
    assert r.json()["reopen_reason"] == "Question 2 unmarked page"
    mine = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
    assert mine[0]["status"] == "in_progress"
    # While reopened the result cannot be approved or corrected.
    assert (
        await api.client.post(f"/api/v1/results/{rid}:approve", headers=admin_h)
    ).status_code == 409

    again = await open_(api, th, mine[0]["id"])
    assert again["read_only"] is False
    r = await put_marks(
        api,
        th,
        sid,
        again["session"]["version"],
        [{"exam_question_id": b["q"]["2b"], "awarded_marks": "2.5", "not_attempted": False}],
    )
    assert r.status_code == 200
    r = await api.client.post(
        f"/api/v1/sessions/{sid}:submit", headers={**th, "If-Match": str(r.json()["version"])}
    )
    assert r.status_code == 200 and r.json()["result_id"] == rid
    result = (await api.client.get(f"/api/v1/results/{rid}", headers=admin_h)).json()
    marks = {m["number"]: m for m in result["marks"]}
    # The result follows the new valuation; the superseded correction is in the history.
    assert marks["2a"]["awarded_marks"] == "2.00" and marks["2a"]["source"] == "manual"
    assert marks["2b"]["awarded_marks"] == "2.50"
    assert result["total"] == "8.00" and result["status"] == "pending_review"
    assert any(h["reason"] == "valuation resubmitted" for h in result["history"])


async def test_withhold_and_bulk_approve(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, _, _, th, _, bs = await evaluated(api, admin_h, n=3)
    rids = [(await submit(api, th, b)).json()["result_id"] for b in bs]
    # one corrected, one withheld, one clean
    result = (await api.client.get(f"/api/v1/results/{rids[0]}", headers=admin_h)).json()
    await api.client.put(
        f"/api/v1/results/{rids[0]}/marks",
        headers={**admin_h, "If-Match": str(result["version"])},
        json={
            "marks": [
                {
                    "exam_question_id": bs[0]["q"]["1"],
                    "awarded_marks": "4",
                    "correction_reason": "x",
                }
            ]
        },
    )
    assert (
        await api.client.post(f"/api/v1/results/{rids[1]}:withhold", headers=admin_h, json={})
    ).status_code == 422
    r = await api.client.post(
        f"/api/v1/results/{rids[1]}:withhold",
        headers=admin_h,
        json={"reason": "Malpractice inquiry"},
    )
    assert r.status_code == 204

    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/results:approve-bulk", headers=admin_h, json={}
    )
    assert r.status_code == 422  # explicit confirmation required
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/results:approve-bulk", headers=admin_h, json={"confirm": True}
    )
    assert r.status_code == 200 and r.json() == {"approved": 1, "skipped": 1}

    listing = (await api.client.get(f"/api/v1/exams/{exam_id}/results", headers=admin_h)).json()
    status = {i["id"]: i for i in listing["items"]}
    assert status[rids[0]]["status"] == "pending_review" and status[rids[0]]["corrected"] is True
    assert status[rids[1]]["status"] == "withheld"
    assert status[rids[2]]["status"] == "approved"
    assert listing["counts"] == {"pending_review": 1, "withheld": 1, "approved": 1}
    pending = (
        await api.client.get(
            f"/api/v1/exams/{exam_id}/results?status=pending_review", headers=admin_h
        )
    ).json()
    assert [i["id"] for i in pending["items"]] == [rids[0]]


async def test_result_requires_submitted_valuation_in_database(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    _, subs, _, _, _, (b,) = await evaluated(api, admin_h)
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="requires a submitted teacher valuation"):
            await conn.execute(
                text(
                    "insert into public.submission_results (submission_id, source_session_id, "
                    "total) values (:sub, :s, 0)"
                ),
                {"sub": subs[0], "s": b["session"]["id"]},
            )
