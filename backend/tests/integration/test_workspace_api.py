"""Phase 5: evaluation workspace — sessions, annotations, marks, isolation, concurrency."""

from __future__ import annotations

import json
import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.conftest import ApiEnv, requires_db
from tests.support.db import SeededUser
from tests.support.flows import create_exam, upload_scripts

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


async def assigned(
    api: ApiEnv, admin_h: dict[str, str], n: int = 1, teacher: SeededUser | None = None
) -> tuple[str, list[str], SeededUser, dict[str, str], list[dict[str, Any]]]:
    exam_id = await create_exam(api, admin_h)
    tag = uuid.uuid4().hex[:4].upper()
    subs = await upload_scripts(api, admin_h, exam_id, [f"W{tag}{i}" for i in range(n)])
    teacher = teacher or await api.user("teacher")
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles",
        headers=admin_h,
        json={"name": "W", "submission_ids": subs},
    )
    bundle_id = r.json()["id"]
    r = await api.client.post(
        f"/api/v1/bundles/{bundle_id}:assign", headers=admin_h, json={"teacher_id": str(teacher.id)}
    )
    assert r.status_code == 200, r.text
    th = api.headers(teacher)
    mine = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
    return exam_id, subs, teacher, th, mine


async def open_(api: ApiEnv, th: dict[str, str], assignment_id: str) -> dict[str, Any]:
    r = await api.client.post(f"/api/v1/assignments/{assignment_id}/session", headers=th)
    assert r.status_code == 200, r.text
    return dict(r.json())


def pen(page: int = 1, aid: str | None = None) -> dict[str, Any]:
    return {
        "id": aid or str(uuid.uuid4()),
        "page_number": page,
        "type": "pen",
        "z_index": 1,
        "data": {
            "points": [[0.1021, 0.331], [0.1034, 0.3322], [0.2, 0.4]],
            "width": 0.0025,
            "color": "#d32f2f",
            "opacity": 1.0,
        },
    }


async def put_batch(
    api: ApiEnv,
    th: dict[str, str],
    sid: str,
    version: int | None,
    upserts: list[dict[str, Any]] | None = None,
    deletes: list[str] | None = None,
    batch_id: str | None = None,
) -> Any:
    headers = dict(th)
    if version is not None:
        headers["If-Match"] = str(version)
    return await api.client.put(
        f"/api/v1/sessions/{sid}/annotations:batch",
        headers=headers,
        json={
            "batch_id": batch_id or str(uuid.uuid4()),
            "upserts": upserts or [],
            "deletes": deletes or [],
        },
    )


def leaf_ids(bundle: dict[str, Any]) -> dict[str, str]:
    out: dict[str, str] = {}

    def walk(qs: list[dict[str, Any]]) -> None:
        for q in qs:
            out[q["number"]] = q["id"]
            walk(q["children"])

    for s in bundle["structure"]["sections"]:
        walk(s["questions"])
    return out


# ----------------------------------------------------------------------------- opening


async def test_open_and_resume(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, _, th, mine = await assigned(api, admin_h)
    b = await open_(api, th, mine[0]["id"])
    assert b["read_only"] is False and b["session"]["version"] == 1
    assert b["register_number"].startswith("W") and len(b["pages"]) == 2
    assert b["file_url"].endswith(f"originals/{exam_id}/{subs[0]}.pdf?expires=300")
    assert b["structure"]["sections"][0]["label"] == "A"
    assert b["marks"]["totals"]["overall"] == "0.00" and b["annotations"] == []

    again = await open_(api, th, mine[0]["id"])
    assert again["session"]["id"] == b["session"]["id"]

    mine = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
    assert mine[0]["status"] == "in_progress"
    sub = (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=admin_h)).json()
    assert sub["status"] == "in_evaluation"
    async with api.engine.connect() as conn:
        opens = (
            await conn.execute(
                text(
                    "select count(*) from public.audit_logs where action = 'session.open' "
                    "and entity_id = :s"
                ),
                {"s": b["session"]["id"]},
            )
        ).scalar()
    assert opens == 1
    # The original was never touched: only signed reads were issued for it.
    assert not [
        c
        for c in api.storage.calls
        if c[0] in ("move", "remove") and subs[0] in c[2] and "originals" in c[2].split("->")[0]
    ]


async def test_only_the_assigned_teacher_can_open(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    other = api.headers(await api.user("teacher"))
    r = await api.client.post(f"/api/v1/assignments/{mine[0]['id']}/session", headers=other)
    assert r.status_code == 404
    r = await api.client.post(f"/api/v1/assignments/{mine[0]['id']}/session", headers=admin_h)
    assert r.status_code == 403
    r = await api.client.post(f"/api/v1/assignments/{uuid.uuid4()}/session", headers=th)
    assert r.status_code == 404


# ------------------------------------------------------------------------- annotations


async def test_annotation_roundtrip_and_versioning(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    stroke = pen()
    tick = {
        "id": str(uuid.uuid4()),
        "page_number": 2,
        "type": "tick",
        "z_index": 2,
        "data": {"x": 0.81, "y": 0.42, "size": 0.035, "color": "#2e7d32"},
    }
    note = {
        "id": str(uuid.uuid4()),
        "page_number": 2,
        "type": "text",
        "z_index": 3,
        "data": {
            "x": 0.1,
            "y": 0.9,
            "w": 0.4,
            "text": "Explain step 2",
            "font_size": 0.018,
            "color": "#1d4ed8",
        },
    }

    assert (await put_batch(api, th, sid, None, [stroke])).status_code == 428
    batch_id = str(uuid.uuid4())
    r = await put_batch(api, th, sid, 1, [stroke, tick, note], batch_id=batch_id)
    assert r.status_code == 200 and r.json() == {"version": 2, "applied": 3}

    listed = (await api.client.get(f"/api/v1/sessions/{sid}/annotations", headers=th)).json()
    by_id = {a["id"]: a for a in listed}
    # Normalized coordinates come back exactly as stored.
    assert by_id[stroke["id"]]["data"] == stroke["data"]
    assert by_id[tick["id"]]["data"] == tick["data"] and by_id[note["id"]]["page_number"] == 2
    page2 = (await api.client.get(f"/api/v1/sessions/{sid}/annotations?page=2", headers=th)).json()
    assert {a["id"] for a in page2} == {tick["id"], note["id"]}

    # A retry of the same batch after a lost response is idempotent.
    r = await put_batch(api, th, sid, 1, [stroke, tick, note], batch_id=batch_id)
    assert r.status_code == 200 and r.json() == {"version": 2, "applied": 0}
    # A different batch based on an old version is a conflict.
    r = await put_batch(api, th, sid, 1, [pen()])
    assert r.status_code == 409 and r.json()["error"]["code"] == "VERSION_CONFLICT"
    assert r.json()["error"]["details"][0]["message"] == "2"

    moved = {**stroke, "data": {**stroke["data"], "color": "#000000"}}
    r = await put_batch(api, th, sid, 2, [moved], deletes=[str(tick["id"])])
    assert r.json() == {"version": 3, "applied": 2}
    listed = (await api.client.get(f"/api/v1/sessions/{sid}/annotations", headers=th)).json()
    assert {a["id"] for a in listed} == {stroke["id"], note["id"]}
    assert next(a for a in listed if a["id"] == stroke["id"])["data"]["color"] == "#000000"

    reopened = await open_(api, th, mine[0]["id"])
    assert reopened["session"]["version"] == 3 and len(reopened["annotations"]) == 2


@pytest.mark.parametrize(
    ("mutate", "status"),
    [
        (lambda a: a.update(page_number=3), 422),  # script has 2 pages
        (lambda a: a["data"].update(points=[[1.5, 0.2]]), 422),  # outside the page
        (lambda a: a.update(type="tick"), 422),  # shape mismatch
        (lambda a: a.update(owner="someone-else"), 422),  # unknown field
    ],
)
async def test_annotation_validation(
    api: ApiEnv, admin_h: dict[str, str], mutate: Any, status: int
) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    a = pen()
    mutate(a)
    r = await put_batch(api, th, sid, 1, [a])
    assert r.status_code == status, r.text


async def test_batch_limits_and_conflicting_ops(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    assert (await put_batch(api, th, sid, 1, [pen() for _ in range(501)])).status_code == 422
    a = pen()
    assert (await put_batch(api, th, sid, 1, [a, a])).status_code == 422
    assert (await put_batch(api, th, sid, 1, [a], deletes=[a["id"]])).status_code == 422
    r = await api.client.put(
        f"/api/v1/sessions/{sid}/annotations:batch",
        headers={**th, "If-Match": "abc"},
        json={"batch_id": str(uuid.uuid4())},
    )
    assert r.status_code == 400


async def test_annotation_ids_cannot_cross_sessions(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th1, m1 = await assigned(api, admin_h)
    _, _, _, th2, m2 = await assigned(api, admin_h)
    s1 = (await open_(api, th1, m1[0]["id"]))["session"]["id"]
    s2 = (await open_(api, th2, m2[0]["id"]))["session"]["id"]
    a = pen()
    assert (await put_batch(api, th1, s1, 1, [a])).status_code == 200
    r = await put_batch(api, th2, s2, 1, [{**a, "data": {**a["data"], "color": "#000000"}}])
    assert r.status_code == 409
    listed = (await api.client.get(f"/api/v1/sessions/{s1}/annotations", headers=th1)).json()
    assert listed[0]["data"]["color"] == "#d32f2f"  # untouched


# ------------------------------------------------------------------------------- marks


async def test_marks_totals_validation_and_history(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, _, teacher, th, mine = await assigned(api, admin_h)
    b = await open_(api, th, mine[0]["id"])
    sid, q = b["session"]["id"], leaf_ids(b)
    url = f"/api/v1/sessions/{sid}/marks"

    def body(*marks: dict[str, Any], batch_id: str | None = None) -> dict[str, Any]:
        return {"batch_id": batch_id or str(uuid.uuid4()), "marks": list(marks)}

    bid = str(uuid.uuid4())
    r = await api.client.put(
        url,
        headers={**th, "If-Match": "1"},
        json=body(
            {"exam_question_id": q["1"], "awarded_marks": "3.5"},
            {"exam_question_id": q["2a"], "awarded_marks": "2", "comment": "Partly correct"},
            {"exam_question_id": q["2b"], "not_attempted": True},
            batch_id=bid,
        ),
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["version"] == 2
    assert out["totals"]["overall"] == "5.50" and out["totals"]["sections"][0]["total"] == "5.50"
    assert out["unmarked_question_ids"] == []

    # Idempotent retry; conflicting stale batch.
    again = await api.client.put(
        url,
        headers={**th, "If-Match": "1"},
        json=body({"exam_question_id": q["1"], "awarded_marks": "3.5"}, batch_id=bid),
    )
    assert again.status_code == 200 and again.json()["version"] == 2
    stale = await api.client.put(
        url,
        headers={**th, "If-Match": "1"},
        json=body({"exam_question_id": q["1"], "awarded_marks": "1"}),
    )
    assert stale.status_code == 409

    bad_cases: list[tuple[dict[str, Any], str]] = [
        ({"exam_question_id": q["1"], "awarded_marks": "4.5"}, "exceeds the maximum"),
        ({"exam_question_id": q["1"], "awarded_marks": "1.3"}, "multiples of 0.50"),
        ({"exam_question_id": q["2"], "awarded_marks": "1"}, "without sub-questions"),
        ({"exam_question_id": str(uuid.uuid4()), "awarded_marks": "1"}, "without sub-questions"),
        (
            {"exam_question_id": q["1"], "awarded_marks": "1", "not_attempted": True},
            "both marked and not attempted",
        ),
        ({"exam_question_id": q["1"], "awarded_marks": "-1"}, "greater_than_equal"),
    ]
    for mark, fragment in bad_cases:
        r = await api.client.put(url, headers={**th, "If-Match": "2"}, json=body(mark))
        assert r.status_code == 422 and fragment in r.text, (mark, r.text)

    r = await api.client.put(
        url,
        headers={**th, "If-Match": "2"},
        json=body({"exam_question_id": q["1"], "awarded_marks": "4"}),
    )
    assert r.json()["totals"]["overall"] == "6.00"

    hist = (await api.client.get(f"/api/v1/sessions/{sid}/history", headers=th)).json()
    q1 = [h for h in hist if h["exam_question_id"] == q["1"]]
    assert [(h["old_awarded"], h["new_awarded"]) for h in q1] == [(None, "3.50"), ("3.50", "4.00")]
    assert all(h["changed_by"] == str(teacher.id) for h in hist)
    session = (await api.client.get(f"/api/v1/sessions/{sid}", headers=admin_h)).json()
    assert session["computed_total"] == "6.00"
    async with api.engine.connect() as conn:
        audits = (
            await conn.execute(
                text(
                    "select count(*) from public.audit_logs where action = 'marks.update' "
                    "and entity_id = :s"
                ),
                {"s": sid},
            )
        ).scalar()
    assert audits == 2
    assert exam_id


# ------------------------------------------------------------------- isolation & state


async def test_cross_teacher_isolation(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    other_teacher = await api.user("teacher")
    other = api.headers(other_teacher)
    for path in ("", "/annotations", "/marks", "/history"):
        assert (
            await api.client.get(f"/api/v1/sessions/{sid}{path}", headers=other)
        ).status_code == 404
    assert (await put_batch(api, other, sid, 1, [pen()])).status_code == 404
    r = await api.client.put(
        f"/api/v1/sessions/{sid}/marks",
        headers={**other, "If-Match": "1"},
        json={"batch_id": str(uuid.uuid4()), "marks": []},
    )
    assert r.status_code == 404
    r = await api.client.patch(f"/api/v1/sessions/{sid}", headers=other, json={"last_page": 2})
    assert r.status_code == 404
    # Admin: read-only access.
    assert (
        await api.client.get(f"/api/v1/sessions/{sid}/marks", headers=admin_h)
    ).status_code == 200
    assert (await put_batch(api, admin_h, sid, 1, [pen()])).status_code == 403

    async with api.engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": str(other_teacher.id)})},
        )
        await conn.execute(text("set local role authenticated"))
        for table in (
            "evaluation_sessions",
            "annotations",
            "question_marks",
            "question_mark_history",
        ):
            n = (await conn.execute(text(f"select count(*) from public.{table}"))).scalar()  # noqa: S608
            assert n == 0, table
        await tx.rollback()


async def test_reassigned_teacher_loses_session(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    assert (await put_batch(api, th, sid, 1, [pen()])).status_code == 200
    new_teacher = await api.user("teacher")
    bundle_id = mine[0]["bundle_id"]
    r = await api.client.post(
        f"/api/v1/bundles/{bundle_id}:reassign",
        headers=admin_h,
        json={"teacher_id": str(new_teacher.id), "reason": "Workload"},
    )
    assert r.status_code == 200
    assert (await api.client.get(f"/api/v1/sessions/{sid}", headers=th)).status_code == 404
    assert (await put_batch(api, th, sid, 2, [pen()])).status_code == 404
    # The old work is kept and visible to administrators.
    assert (
        len((await api.client.get(f"/api/v1/sessions/{sid}/annotations", headers=admin_h)).json())
        == 1
    )
    nh = api.headers(new_teacher)
    new_mine = (await api.client.get("/api/v1/my/assignments", headers=nh)).json()
    fresh = await open_(api, nh, new_mine[0]["id"])
    assert fresh["session"]["id"] != sid and fresh["annotations"] == []
    assert exam_id


async def test_submitted_session_is_frozen(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, teacher, th, mine = await assigned(api, admin_h)
    b = await open_(api, th, mine[0]["id"])
    sid, q = b["session"]["id"], leaf_ids(b)
    a = pen()
    assert (await put_batch(api, th, sid, 1, [a])).status_code == 200
    async with api.engine.begin() as conn:  # Phase 6 adds :submit; simulate it here
        await conn.execute(
            text(
                "update public.evaluation_sessions set status = 'submitted', "
                "submitted_at = now() where id = :s"
            ),
            {"s": sid},
        )
    assert (await put_batch(api, th, sid, 2, [pen()])).status_code == 409
    r = await api.client.put(
        f"/api/v1/sessions/{sid}/marks",
        headers={**th, "If-Match": "2"},
        json={
            "batch_id": str(uuid.uuid4()),
            "marks": [{"exam_question_id": q["1"], "awarded_marks": "1"}],
        },
    )
    assert r.status_code == 409
    assert (await open_(api, th, mine[0]["id"]))["read_only"] is True
    # Database triggers refuse writes even outside the API.
    for sql in (
        "update public.annotations set z_index = 9 where id = :a",
        "delete from public.annotations where id = :a",
    ):
        async with api.engine.connect() as conn:
            with pytest.raises(DBAPIError, match="submitted or withdrawn"):
                await conn.execute(text(sql), {"a": a["id"]})
    assert teacher


async def test_db_mark_rules(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    b = await open_(api, th, mine[0]["id"])
    sid, q = b["session"]["id"], leaf_ids(b)
    cases = [
        (q["1"], "4.5", "exceed the maximum"),
        (q["1"], "0.3", "multiple of"),
        (q["2"], "1", "sub-questions, not on their parent"),
    ]
    for qid, value, message in cases:
        async with api.engine.connect() as conn:
            with pytest.raises(DBAPIError, match=message):
                await conn.execute(
                    text(
                        "insert into public.question_marks (session_id, exam_question_id, "
                        "awarded_marks) values (:s, :q, :v)"
                    ),
                    {"s": sid, "q": qid, "v": value},
                )
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("truncate public.question_mark_history"))


async def test_resume_last_page(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, _, _, th, mine = await assigned(api, admin_h)
    sid = (await open_(api, th, mine[0]["id"]))["session"]["id"]
    r = await api.client.patch(f"/api/v1/sessions/{sid}", headers=th, json={"last_page": 2})
    assert r.status_code == 200 and r.json()["last_page"] == 2 and r.json()["version"] == 1
    assert (await open_(api, th, mine[0]["id"]))["session"]["last_page"] == 2
    r = await api.client.patch(f"/api/v1/sessions/{sid}", headers=th, json={"last_page": 3})
    assert r.status_code == 422
