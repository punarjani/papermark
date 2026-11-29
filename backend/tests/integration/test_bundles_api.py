"""Phase 4: bundles, assignment, teacher isolation (API and RLS), dashboards."""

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


async def setup(
    api: ApiEnv, admin_h: dict[str, str], n: int = 3
) -> tuple[str, list[str], SeededUser, dict[str, str]]:
    exam_id = await create_exam(api, admin_h)
    tag = uuid.uuid4().hex[:4].upper()
    subs = await upload_scripts(api, admin_h, exam_id, [f"R{tag}{i}" for i in range(n)])
    teacher = await api.user("teacher")
    return exam_id, subs, teacher, api.headers(teacher)


async def bundle(
    api: ApiEnv,
    h: dict[str, str],
    exam_id: str,
    subs: list[str],
    name: str = "B1",
    teacher: SeededUser | None = None,
) -> dict[str, Any]:
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles", headers=h, json={"name": name, "submission_ids": subs}
    )
    assert r.status_code == 201, r.text
    b = dict(r.json())
    if teacher:
        r = await api.client.post(
            f"/api/v1/bundles/{b['id']}:assign", headers=h, json={"teacher_id": str(teacher.id)}
        )
        assert r.status_code == 200, r.text
        b = dict(r.json())
    return b


# ------------------------------------------------------------------------- creating bundles


async def test_bundle_requires_published_exam(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id = await create_exam(api, admin_h, publish=False)
    subs = await upload_scripts(api, admin_h, exam_id, ["DRAFT1"])
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles",
        headers=admin_h,
        json={"name": "B", "submission_ids": subs},
    )
    assert r.status_code == 409 and "published" in r.text


async def test_bundle_script_checks(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, _, _ = await setup(api, admin_h)
    other_exam = await create_exam(api, admin_h)
    [foreign] = await upload_scripts(api, admin_h, other_exam, ["FOREIGN1"])
    b = await bundle(api, admin_h, exam_id, subs[:1])
    assert b["status"] == "open" and b["script_count"] == 1 and b["teacher_id"] is None

    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles",
        headers=admin_h,
        json={"name": "b1", "submission_ids": subs[1:]},
    )
    assert r.status_code == 409 and r.json()["error"]["details"][0]["field"] == "name"
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles",
        headers=admin_h,
        json={"name": "B2", "submission_ids": [subs[0], foreign, str(uuid.uuid4())]},
    )
    assert r.status_code == 409
    issues = sorted(d["issue"] for d in r.json()["error"]["details"])
    assert issues == ["bundled", "not_found", "not_found"]


async def test_auto_split_by_size_and_by_teachers(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, _subs, t1, _ = await setup(api, admin_h, n=5)
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles:auto-split", headers=admin_h, json={"size": 2}
    )
    assert r.status_code == 200, r.text
    assert [(b["name"], b["script_count"], b["status"]) for b in r.json()] == [
        ("Bundle 1", 2, "open"),
        ("Bundle 2", 2, "open"),
        ("Bundle 3", 1, "open"),
    ]
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles:auto-split", headers=admin_h, json={"size": 2}
    )
    assert r.status_code == 409  # nothing left

    exam2, _, _, _ = await setup(api, admin_h, n=5)
    t2 = await api.user("teacher")
    r = await api.client.post(
        f"/api/v1/exams/{exam2}/bundles:auto-split",
        headers=admin_h,
        json={"teacher_ids": [str(t1.id), str(t2.id)]},
    )
    out = r.json()
    assert [(b["script_count"], b["status"]) for b in out] == [(3, "assigned"), (2, "assigned")]
    assert {b["teacher_id"] for b in out} == {str(t1.id), str(t2.id)}
    assert all(b["progress"]["assigned"] == b["script_count"] for b in out)
    r = await api.client.post(
        f"/api/v1/exams/{exam2}/bundles:auto-split",
        headers=admin_h,
        json={"size": 2, "teacher_ids": [str(t1.id)]},
    )
    assert r.status_code == 422


# -------------------------------------------------------------------------- assigning


async def test_assign_gives_teacher_access(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, teacher, th = await setup(api, admin_h)
    b = await bundle(api, admin_h, exam_id, subs[:2], teacher=teacher)
    assert b["status"] == "assigned" and b["teacher_name"] == teacher.full_name
    assert b["progress"] == {"total": 2, "assigned": 2, "in_progress": 0, "submitted": 0}

    detail = (await api.client.get(f"/api/v1/bundles/{b['id']}", headers=th)).json()
    assert [s["assignment_status"] for s in detail["scripts"]] == ["assigned", "assigned"]
    assert all(s["student_name"] is None for s in detail["scripts"])  # names hidden
    admin_detail = (await api.client.get(f"/api/v1/bundles/{b['id']}", headers=admin_h)).json()
    assert all(s["student_name"] for s in admin_detail["scripts"])

    mine = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
    assert sorted(a["submission_id"] for a in mine) == sorted(subs[:2])
    assert (await api.client.get("/api/v1/my/bundles", headers=th)).json()[0]["id"] == b["id"]

    # Read access for assigned material only.
    assert (await api.client.get(f"/api/v1/exams/{exam_id}", headers=th)).status_code == 200
    assert (
        await api.client.get(f"/api/v1/exams/{exam_id}/structure", headers=th)
    ).status_code == 200
    assert (
        await api.client.get(f"/api/v1/exams/{exam_id}/marking-schemes/active", headers=th)
    ).status_code == 200
    sub = (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=th)).json()
    assert sub["student_name"] is None and sub["status"] == "assigned"
    assert (
        await api.client.get(f"/api/v1/submissions/{subs[0]}/file-url", headers=th)
    ).status_code == 200
    assert (await api.client.get(f"/api/v1/submissions/{subs[2]}", headers=th)).status_code == 404
    assert (
        await api.client.get(f"/api/v1/submissions/{subs[2]}/file-url", headers=th)
    ).status_code == 404
    # Still admin-only
    assert (
        await api.client.get(f"/api/v1/exams/{exam_id}/submissions", headers=th)
    ).status_code == 403


@pytest.mark.parametrize("who", ["admin", "inactive", "unknown"])
async def test_assign_only_to_active_teachers(
    api: ApiEnv, admin_h: dict[str, str], who: str
) -> None:
    exam_id, subs, _, _ = await setup(api, admin_h, n=1)
    b = await bundle(api, admin_h, exam_id, subs)
    target = (
        (await api.user("admin")).id
        if who == "admin"
        else (await api.user("teacher", active=False)).id
        if who == "inactive"
        else uuid.uuid4()
    )
    r = await api.client.post(
        f"/api/v1/bundles/{b['id']}:assign", headers=admin_h, json={"teacher_id": str(target)}
    )
    assert r.status_code == 422


async def test_cross_teacher_isolation(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, t1, h1 = await setup(api, admin_h)
    t2 = await api.user("teacher")
    h2 = api.headers(t2)
    b1 = await bundle(api, admin_h, exam_id, subs[:1], "B1", t1)
    await bundle(api, admin_h, exam_id, subs[1:2], "B2", t2)

    assert (await api.client.get(f"/api/v1/bundles/{b1['id']}", headers=h2)).status_code == 404
    assert (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=h2)).status_code == 404
    assert (
        await api.client.get(f"/api/v1/submissions/{subs[0]}/file-url", headers=h2)
    ).status_code == 404
    mine = (await api.client.get("/api/v1/my/assignments", headers=h2)).json()
    assert [a["submission_id"] for a in mine] == [subs[1]]

    # Database level: teacher 2's own session sees none of teacher 1's rows.
    async with api.engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": str(t2.id)})},
        )
        await conn.execute(text("set local role authenticated"))
        for table, column, value in [
            ("submissions", "id", subs[0]),
            ("submission_pages", "submission_id", subs[0]),
            ("bundles", "id", b1["id"]),
            ("paper_assignments", "submission_id", subs[0]),
            ("bundle_submissions", "bundle_id", b1["id"]),
        ]:
            n = (
                await conn.execute(
                    text(f"select count(*) from public.{table} where {column} = :v"),  # noqa: S608
                    {"v": value},
                )
            ).scalar()
            assert n == 0, table
        own = (await conn.execute(text("select count(*) from public.submissions"))).scalar()
        assert own == 1
        await tx.rollback()
    assert h1  # teacher 1 headers used for symmetry


async def test_reassign_revokes_old_teacher(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, t1, h1 = await setup(api, admin_h, n=2)
    t2 = await api.user("teacher")
    h2 = api.headers(t2)
    b = await bundle(api, admin_h, exam_id, subs, teacher=t1)
    url = f"/api/v1/bundles/{b['id']}:reassign"
    assert (
        await api.client.post(
            url, headers=admin_h, json={"teacher_id": str(t1.id), "reason": "same"}
        )
    ).status_code == 422
    assert (
        await api.client.post(url, headers=admin_h, json={"teacher_id": str(t2.id), "reason": ""})
    ).status_code == 422
    r = await api.client.post(
        url, headers=admin_h, json={"teacher_id": str(t2.id), "reason": "Teacher on leave"}
    )
    assert r.status_code == 200 and r.json()["teacher_id"] == str(t2.id)

    assert (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=h1)).status_code == 404
    assert (await api.client.get(f"/api/v1/bundles/{b['id']}", headers=h1)).status_code == 404
    assert (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=h2)).status_code == 200
    async with api.engine.connect() as conn:
        rows = (
            await conn.execute(
                text(
                    "select teacher_id, status::text, revoke_reason from public.paper_assignments "
                    "where bundle_id = :b order by assigned_at"
                ),
                {"b": b["id"]},
            )
        ).all()
    revoked = [r for r in rows if r[1] == "revoked"]
    assert len(revoked) == 2 and all(r[0] == t1.id and r[2] == "Teacher on leave" for r in revoked)
    assert sum(1 for r in rows if r[1] == "assigned" and r[0] == t2.id) == 2


async def test_add_and_remove_scripts(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, teacher, th = await setup(api, admin_h, n=3)
    b = await bundle(api, admin_h, exam_id, subs[:1], teacher=teacher)
    r = await api.client.post(
        f"/api/v1/bundles/{b['id']}/submissions", headers=admin_h, json={"submission_ids": subs[1:]}
    )
    assert r.json()["script_count"] == 3 and r.json()["progress"]["assigned"] == 3
    assert (await api.client.get(f"/api/v1/submissions/{subs[2]}", headers=th)).status_code == 200

    r = await api.client.delete(f"/api/v1/bundles/{b['id']}/submissions/{subs[2]}", headers=admin_h)
    assert r.status_code == 204
    assert (await api.client.get(f"/api/v1/submissions/{subs[2]}", headers=th)).status_code == 404
    status = (await api.client.get(f"/api/v1/submissions/{subs[2]}", headers=admin_h)).json()
    assert status["status"] == "ready"
    # The freed script can go into another bundle.
    await bundle(api, admin_h, exam_id, [subs[2]], "B2")


# -------------------------------------------------------------------- database guarantees


async def test_db_one_live_assignment_and_distinct_valuers(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam_id, subs, teacher, _ = await setup(api, admin_h, n=1)
    b = await bundle(api, admin_h, exam_id, subs, teacher=teacher)
    other = await api.user("teacher")
    inactive = await api.user("teacher", active=False)
    insert = (
        "insert into public.paper_assignments (submission_id, bundle_id, teacher_id, "
        "valuation_type) values (:s, :b, :t, cast(:v as public.valuation_type))"
    )
    cases = [
        (other.id, "first", "paper_assignments_one_live"),
        (teacher.id, "second", "already holds a valuation"),
        (inactive.id, "second", "active teachers"),
    ]
    for teacher_id, valuation, message in cases:
        async with api.engine.connect() as conn:
            with pytest.raises(DBAPIError, match=message):
                await conn.execute(
                    text(insert), {"s": subs[0], "b": b["id"], "t": teacher_id, "v": valuation}
                )


async def test_deactivated_teacher_loses_db_access(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, teacher, th = await setup(api, admin_h, n=1)
    await bundle(api, admin_h, exam_id, subs, teacher=teacher)
    await api.client.post(f"/api/v1/teachers/{teacher.id}:deactivate", headers=admin_h)
    async with api.engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": str(teacher.id)})},
        )
        await conn.execute(text("set local role authenticated"))
        assert (await conn.execute(text("select count(*) from public.submissions"))).scalar() == 0
        await tx.rollback()
    assert (await api.client.get(f"/api/v1/submissions/{subs[0]}", headers=th)).status_code == 403


# ------------------------------------------------------------------------------ dashboards


async def test_dashboards_and_progress(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, teacher, th = await setup(api, admin_h, n=3)
    await bundle(api, admin_h, exam_id, subs[:2], teacher=teacher)

    d = (await api.client.get("/api/v1/dashboard/teacher", headers=th)).json()
    assert (d["assigned"], d["in_progress"], d["submitted"], d["bundles"]) == (2, 0, 0, 1)
    assert d["exams"][0]["total"] == 2

    p = (await api.client.get(f"/api/v1/exams/{exam_id}/progress", headers=admin_h)).json()
    assert p["scripts_total"] == 3 and p["scripts_ready_unbundled"] == 1
    assert p["scripts_by_status"] == {"assigned": 2, "ready": 1}
    assert p["teachers"][0]["teacher_id"] == str(teacher.id)
    assert p["teachers"][0]["progress"]["assigned"] == 2

    a = (await api.client.get("/api/v1/dashboard/admin", headers=admin_h)).json()
    assert a["exams_by_status"].get("published", 0) >= 1
    assert a["assignments"]["assigned"] >= 2

    w = (await api.client.get(f"/api/v1/teachers/{teacher.id}", headers=admin_h)).json()
    assert w["workload"] == {"bundles": 1, "assigned": 2, "in_progress": 0, "submitted": 0}

    assert (await api.client.get("/api/v1/dashboard/admin", headers=th)).status_code == 403
    assert (await api.client.get("/api/v1/dashboard/teacher", headers=admin_h)).status_code == 403
    assert (
        await api.client.get(f"/api/v1/exams/{exam_id}/progress", headers=th)
    ).status_code == 403


async def test_list_filter_by_bundle_membership(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, _, _ = await setup(api, admin_h, n=3)
    await bundle(api, admin_h, exam_id, subs[:1])
    base = f"/api/v1/exams/{exam_id}/submissions"
    free = (await api.client.get(f"{base}?assigned=false", headers=admin_h)).json()["items"]
    taken = (await api.client.get(f"{base}?assigned=true", headers=admin_h)).json()["items"]
    assert sorted(s["id"] for s in free) == sorted(subs[1:])
    assert [s["id"] for s in taken] == [subs[0]]
