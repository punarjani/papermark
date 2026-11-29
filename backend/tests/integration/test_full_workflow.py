"""End-to-end institutional workflow through the real API and database (synthetic data).

The 15 steps of the evaluation workflow, in order:
 1 admin creates an exam            9 the system calculates totals
 2 question structure + schemes    10 teachers submit
 3 admin uploads answer scripts    11 admin reviews
 4 admin creates bundles           12 admin corrects a mark with a reason
 5 bundles assigned to teachers    13 admin gives final approval
 6 teachers sign in                14 final evaluated PDFs and results are generated
 7 teachers open their scripts     15 the whole activity is in the audit history
 8 teachers annotate and mark
"""

from __future__ import annotations

import io
import uuid
from typing import Any

import pymupdf
import pytest
from sqlalchemy import text

from app.db.session import Database, build_sessionmaker
from app.jobs.runner import JobRunner
from tests.conftest import ApiEnv, requires_db
from tests.support.flows import upload_scripts

pytestmark = [pytest.mark.db, requires_db]


def pen(page: int, x: float, y: float) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "page_number": page,
        "type": "pen",
        "z_index": 1,
        "data": {
            "points": [[x, y], [x + 0.1, y + 0.02]],
            "width": 0.003,
            "color": "#d32f2f",
            "opacity": 1,
        },
    }


def tick(page: int, x: float, y: float) -> dict[str, Any]:
    return {
        "id": str(uuid.uuid4()),
        "page_number": page,
        "type": "tick",
        "z_index": 2,
        "data": {"x": x, "y": y, "size": 0.04, "color": "#15803d"},
    }


async def test_complete_admin_teacher_admin_workflow(api: ApiEnv) -> None:
    admin = await api.user("admin")
    ah = api.headers(admin)

    # 1. Exam
    r = await api.client.post(
        "/api/v1/exams",
        headers=ah,
        json={
            "code": f"E2E-{uuid.uuid4().hex[:6]}",
            "title": "Synthetic Physics Midterm",
            "course_code": "PHY101",
            "course_name": "Physics",
            "academic_year": "2026-27",
            "total_max_marks": "20",
            "pass_marks": "8",
            "marks_step": "0.5",
        },
    )
    assert r.status_code == 201, r.text
    exam_id = r.json()["id"]

    # 2. Structure (section A compulsory with sub-questions, section B answer any 1) + schemes
    r = await api.client.put(
        f"/api/v1/exams/{exam_id}/structure",
        headers=ah,
        json={
            "sections": [
                {
                    "label": "A",
                    "max_marks": "10",
                    "questions": [
                        {"number": "1", "max_marks": "4"},
                        {
                            "number": "2",
                            "max_marks": "6",
                            "children": [
                                {"number": "2a", "max_marks": "3"},
                                {"number": "2b", "max_marks": "3"},
                            ],
                        },
                    ],
                },
                {
                    "label": "B",
                    "max_marks": "10",
                    "required_answers": 1,
                    "choice_rule": "best_n",
                    "questions": [
                        {"number": "3", "max_marks": "10"},
                        {"number": "4", "max_marks": "10"},
                    ],
                },
            ]
        },
    )
    assert r.status_code == 200, r.text
    structure = r.json()
    ids: dict[str, str] = {}

    def walk(qs: list[dict[str, Any]]) -> None:
        for q in qs:
            ids[q["number"]] = q["id"]
            walk(q["children"])

    for s in structure["sections"]:
        walk(s["questions"])
    maxima = {"1": "4", "2a": "3", "2b": "3", "3": "10", "4": "10"}
    for number in ("1", "2a", "2b", "3", "4"):
        r = await api.client.post(
            f"/api/v1/exams/{exam_id}/questions/{ids[number]}/marking-schemes",
            headers=ah,
            json={
                "model_answer": f"Synthetic model answer {number}",
                "rubric": [{"id": "R1", "description": "key idea", "marks": maxima[number]}],
            },
        )
        assert r.status_code == 201, r.text
    assert (
        await api.client.post(f"/api/v1/exams/{exam_id}:publish", headers=ah)
    ).status_code == 200

    # 3. Upload four synthetic scripts (validated, private storage)
    tag = uuid.uuid4().hex[:4].upper()
    regs = [f"E2E{tag}{i}" for i in range(4)]
    subs = await upload_scripts(api, ah, exam_id, regs)
    listing = (await api.client.get(f"/api/v1/exams/{exam_id}/submissions", headers=ah)).json()
    assert {s["status"] for s in listing["items"]} == {"ready"}
    originals = {
        k: hashlib_of(v) for k, v in api.storage.objects.items() if k[0] == "answer-scripts"
    }

    # 4-5. Bundles split across two teachers and assigned
    t1, t2 = await api.user("teacher"), await api.user("teacher")
    assert (
        await api.client.post(f"/api/v1/exams/{exam_id}:start-evaluation", headers=ah)
    ).status_code == 200
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/bundles:auto-split",
        headers=ah,
        json={"teacher_ids": [str(t1.id), str(t2.id)]},
    )
    assert r.status_code == 200, r.text
    assert sorted(b["script_count"] for b in r.json()) == [2, 2]

    # 6. Teachers sign in and see only their own work
    mine: dict[str, list[dict[str, Any]]] = {}
    for t in (t1, t2):
        th = api.headers(t)
        me = (await api.client.get("/api/v1/me", headers=th)).json()
        assert me["role"] == "teacher"
        mine[str(t.id)] = (await api.client.get("/api/v1/my/assignments", headers=th)).json()
        assert len(mine[str(t.id)]) == 2
    other = mine[str(t2.id)][0]["id"]
    assert (
        await api.client.post(f"/api/v1/assignments/{other}/session", headers=api.headers(t1))
    ).status_code == 404

    # 7-10. Open, annotate, mark, totals, submit
    plan = {  # per script: marks (1, 2a, 2b, 3, 4) → expected teacher total
        0: ({"1": "4", "2a": "3", "2b": "2.5", "3": "8", "4": None}, "17.50"),
        1: ({"1": "2", "2a": "1", "2b": None, "3": "3", "4": "6"}, "9.00"),  # best of 3/4 counts 6
        2: ({"1": "1", "2a": "0", "2b": "0", "3": "2", "4": None}, "3.00"),
        3: ({"1": "3.5", "2a": "2", "2b": "2", "3": None, "4": "9.5"}, "17.00"),
    }
    sessions: list[dict[str, Any]] = []
    i = 0
    for t in (t1, t2):
        th = api.headers(t)
        for a in mine[str(t.id)]:
            b = (await api.client.post(f"/api/v1/assignments/{a['id']}/session", headers=th)).json()
            sid, version = b["session"]["id"], b["session"]["version"]
            r = await api.client.put(
                f"/api/v1/sessions/{sid}/annotations:batch",
                headers={**th, "If-Match": str(version)},
                json={
                    "batch_id": str(uuid.uuid4()),
                    "upserts": [pen(1, 0.2, 0.3), tick(2, 0.6, 0.4)],
                    "deletes": [],
                },
            )
            assert r.status_code == 200, r.text
            version = r.json()["version"]
            values, expected = plan[i]
            marks = [
                {"exam_question_id": ids[n], "awarded_marks": v}
                if v is not None
                else {"exam_question_id": ids[n], "not_attempted": n in ("2b",)}
                for n, v in values.items()
                if v is not None or n == "2b"
            ]
            r = await api.client.put(
                f"/api/v1/sessions/{sid}/marks",
                headers={**th, "If-Match": str(version)},
                json={"batch_id": str(uuid.uuid4()), "marks": marks},
            )
            assert r.status_code == 200, r.text
            assert r.json()["totals"]["overall"] == expected, (i, r.json()["totals"])
            version = r.json()["version"]
            r = await api.client.post(
                f"/api/v1/sessions/{sid}:submit", headers={**th, "If-Match": str(version)}
            )
            assert r.status_code == 200, r.text
            sessions.append(
                {
                    "sid": sid,
                    "result": r.json()["result_id"],
                    "teacher": t,
                    "expected": expected,
                    "register": b["register_number"],
                }
            )
            i += 1

    # 11. Admin review
    results = (await api.client.get(f"/api/v1/exams/{exam_id}/results", headers=ah)).json()
    assert results["counts"] == {"pending_review": 4}

    # 12. Correction with a mandatory reason on the low script
    low = next(s for s in sessions if s["expected"] == "3.00")
    detail = (await api.client.get(f"/api/v1/results/{low['result']}", headers=ah)).json()
    r = await api.client.put(
        f"/api/v1/results/{low['result']}/marks",
        headers={**ah, "If-Match": str(detail["version"])},
        json={
            "marks": [
                {
                    "exam_question_id": ids["2a"],
                    "awarded_marks": "2",
                    "correction_reason": "Second method in the margin is correct",
                }
            ]
        },
    )
    assert r.status_code == 200 and r.json()["total"] == "5.00"

    # 13. Final approval (individually for the corrected one, bulk for the rest)
    assert (
        await api.client.post(f"/api/v1/results/{low['result']}:approve", headers=ah)
    ).status_code == 204
    r = await api.client.post(
        f"/api/v1/exams/{exam_id}/results:approve-bulk", headers=ah, json={"confirm": True}
    )
    assert r.json() == {"approved": 3, "skipped": 0}

    # 14. Evaluated PDFs and results
    async with api.engine.begin() as conn:  # only this exam's jobs
        await conn.execute(
            text(
                "update public.jobs set status = 'cancelled' where status = 'queued' "
                "and not (payload ->> 'submission_id' = any(:s))"
            ),
            {"s": subs},
        )
    await JobRunner(
        Database(build_sessionmaker(api.engine)), api.storage, api.app.state.settings
    ).run_until_idle()
    for sub_id in subs:
        url = (
            await api.client.get(f"/api/v1/submissions/{sub_id}/evaluated-pdf-url", headers=ah)
        ).json()
        key = next(
            k
            for k in api.storage.objects
            if k[0] == "evaluated-scripts"
            and sub_id in k[1]
            and k[1].endswith(f"v{url['version']}.pdf")
        )
        with pymupdf.open(stream=api.storage.objects[key], filetype="pdf") as doc:
            assert doc.page_count == 3 and "Final (approved)" in doc[-1].get_text()
    for k, h in originals.items():  # originals never changed
        assert hashlib_of(api.storage.objects[k]) == h
    report = (await api.client.get(f"/api/v1/exams/{exam_id}/reports/marks", headers=ah)).json()
    totals = sorted(row[-1] for row in report["rows"])
    assert totals == [5.0, 9.0, 17.0, 17.5]
    summary = (await api.client.get(f"/api/v1/exams/{exam_id}/reports/summary", headers=ah)).json()
    assert summary["approved"] == 4 and summary["pass_count"] == 3
    xlsx = await api.client.get(
        f"/api/v1/exams/{exam_id}/reports/marks?format=xlsx&approved_only=true", headers=ah
    )
    assert xlsx.status_code == 200 and len(io.BytesIO(xlsx.content).getvalue()) > 1000

    # 15. Audit history covers the whole workflow
    page = (
        await api.client.get(f"/api/v1/audit-logs?exam_id={exam_id}&limit=200", headers=ah)
    ).json()
    actions = {e["action"] for e in page["items"]}
    for expected in (
        "submission.upload_slots",
        "submission.finalize",
        "session.open",
        "marks.update",
        "session.submit",
        "result.correct",
        "result.approve",
        "result.approve_bulk",
        "evaluated_pdf.generate",
        "report.marks_export",
    ):
        assert expected in actions, expected
    correct = next(e for e in page["items"] if e["action"] == "result.correct")
    assert correct["actor_id"] == str(admin.id) and correct["after"]["changes"][0]["reason"]
    teacher_actions = {e["actor_id"] for e in page["items"] if e["action"] == "session.submit"}
    assert teacher_actions == {str(t1.id), str(t2.id)}


def hashlib_of(data: bytes) -> str:
    import hashlib

    return hashlib.sha256(data).hexdigest()
