"""Phase 9: reports against stored results (synthetic data)."""

from __future__ import annotations

import csv
import io
import uuid
from typing import Any

import pytest
from openpyxl import load_workbook
from sqlalchemy import text

from tests.conftest import ApiEnv, requires_db
from tests.integration.test_evaluation_api import evaluated, put_marks, submit

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


async def scenario(
    api: ApiEnv, admin_h: dict[str, str]
) -> tuple[str, list[dict[str, Any]], list[str]]:
    """3 scripts by one teacher: totals 5.5, 5.5 → corrected to 6 and approved, 5.5 → modified."""
    exam_id, _, _, th, _, bs = await evaluated(api, admin_h, n=3)
    # Third script: change 2b to 3 before submitting (total 8.5).
    r = await put_marks(
        api,
        th,
        bs[2]["session"]["id"],
        bs[2]["version"],
        [{"exam_question_id": bs[2]["q"]["2b"], "awarded_marks": "3"}],
    )
    bs[2]["version"] = r.json()["version"]
    rids = []
    for b in bs:
        r = await submit(api, th, b)
        assert r.status_code == 200, r.text
        rids.append(r.json()["result_id"])
    detail = (await api.client.get(f"/api/v1/results/{rids[1]}", headers=admin_h)).json()
    r = await api.client.put(
        f"/api/v1/results/{rids[1]}/marks",
        headers={**admin_h, "If-Match": str(detail["version"])},
        json={
            "marks": [
                {
                    "exam_question_id": bs[1]["q"]["1"],
                    "awarded_marks": "4",
                    "correction_reason": "recheck",
                }
            ]
        },
    )
    assert r.status_code == 200
    assert (
        await api.client.post(f"/api/v1/results/{rids[1]}:approve", headers=admin_h)
    ).status_code == 204
    return exam_id, bs, rids


async def test_marks_report_matches_stored_results(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, bs, _ = await scenario(api, admin_h)
    r = await api.client.get(f"/api/v1/exams/{exam_id}/reports/marks", headers=admin_h)
    assert r.status_code == 200
    data = r.json()
    assert data["header"][-1] == "Total" and len(data["rows"]) == 3
    totals = sorted(row[-1] for row in data["rows"])
    assert totals == [5.5, 6.0, 8.5]
    async with api.engine.connect() as conn:
        db_totals = sorted(
            float(t)
            for (t,) in await conn.execute(
                text(
                    "select r.total from public.submission_results r join public.submissions s "
                    "on s.id = r.submission_id where s.exam_id = :e"
                ),
                {"e": exam_id},
            )
        )
    assert totals == db_totals
    na_col = data["header"].index("Q2b (/3)")
    assert sorted(str(row[na_col]) for row in data["rows"]) == ["3.0", "NA", "NA"]

    r = await api.client.get(
        f"/api/v1/exams/{exam_id}/reports/marks?format=csv&approved_only=true", headers=admin_h
    )
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/csv")
    assert "attachment" in r.headers["content-disposition"]
    lines = list(csv.reader(io.StringIO(r.content.decode("utf-8-sig"))))
    assert len(lines) == 2 and lines[1][2] == "approved" and lines[1][-1] == "6.0"

    r = await api.client.get(f"/api/v1/exams/{exam_id}/reports/marks?format=xlsx", headers=admin_h)
    assert r.status_code == 200
    ws = load_workbook(io.BytesIO(r.content))["Marks"]
    assert ws.max_row == 5  # title + header + 3 rows
    async with api.engine.connect() as conn:
        n = (
            await conn.execute(
                text(
                    "select count(*) from public.audit_logs where action = 'report.marks_export' "
                    "and entity_id = :e"
                ),
                {"e": exam_id},
            )
        ).scalar()
    assert n == 3
    assert bs


async def test_analysis_summary_and_teacher_reports(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, bs, _ = await scenario(api, admin_h)
    qa = {
        q["number"]: q
        for q in (
            await api.client.get(
                f"/api/v1/exams/{exam_id}/reports/question-analysis", headers=admin_h
            )
        ).json()
    }
    assert qa["1"]["answered"] == 3 and qa["1"]["mean"] == "3.67" and qa["1"]["full_marks"] == 1
    assert (
        qa["2b"]["not_attempted"] == 2 and qa["2b"]["answered"] == 1 and qa["2b"]["mean"] == "3.00"
    )

    s = (await api.client.get(f"/api/v1/exams/{exam_id}/reports/summary", headers=admin_h)).json()
    assert s["results"] == 3 and s["approved"] == 1 and s["count"] == 3
    assert s["mean"] == "6.67" and s["highest"] == "8.50" and sum(s["distribution"]) == 3
    s = (
        await api.client.get(
            f"/api/v1/exams/{exam_id}/reports/summary?approved_only=true", headers=admin_h
        )
    ).json()
    assert s["count"] == 1 and s["mean"] == "6.00"

    t = (
        await api.client.get(f"/api/v1/exams/{exam_id}/reports/teacher-summary", headers=admin_h)
    ).json()
    assert len(t) == 1
    assert t[0]["assigned"] == 3 and t[0]["submitted"] == 3 and t[0]["in_progress"] == 0
    assert t[0]["corrected_scripts"] == 1 and t[0]["corrections"] == 1
    assert t[0]["mean_minutes"] is not None and t[0]["mean_total"] == "6.50"

    ai = (
        await api.client.get(f"/api/v1/exams/{exam_id}/reports/ai-agreement", headers=admin_h)
    ).json()
    assert ai["suggestions"] == 0 and ai["mean_abs_diff"] is None

    th = api.headers(uuid.UUID(bs[0]["session"]["teacher_id"]))
    for path in ("marks", "summary", "question-analysis", "teacher-summary", "ai-agreement"):
        assert (
            await api.client.get(f"/api/v1/exams/{exam_id}/reports/{path}", headers=th)
        ).status_code == 403
    assert (
        await api.client.get(f"/api/v1/exams/{uuid.uuid4()}/reports/summary", headers=admin_h)
    ).status_code == 404


async def test_ai_agreement_compares_with_final_marks(api: ApiEnv, admin_h: dict[str, str]) -> None:
    from app.ai.circuit import CIRCUIT
    from app.jobs import ai_evaluate
    from tests.integration.test_ai_api import ANSWERS, ai_exam, runner, suggestions
    from tests.integration.test_workspace_api import leaf_ids
    from tests.support.ai_fakes import FakeText, FakeVision, fake_providers

    ai_evaluate.providers_override = fake_providers(FakeVision(answers=ANSWERS), FakeText())
    CIRCUIT.success()
    try:
        async with api.engine.begin() as conn:
            await conn.execute(
                text(
                    "update public.jobs set status = 'cancelled' "
                    "where status in ('queued','running')"
                )
            )
        exam_id, subs, _, th, _, b = await ai_exam(api, admin_h)
        q = leaf_ids(b)
        await api.client.post(
            f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={}
        )
        await runner(api).run_until_idle()
        s = await suggestions(api, th, subs[0])
        r = await api.client.post(
            f"/api/v1/ai-evaluations/{s[q['1']]['id']}:modify",
            headers={**th, "If-Match": str(b["session"]["version"])},
            json={"batch_id": str(uuid.uuid4()), "awarded_marks": "3"},
        )
        assert r.status_code == 200
        await api.client.post(
            f"/api/v1/ai-evaluations/{s[q['2a']]['id']}:reject", headers=th, json={}
        )
        r = await put_marks(
            api,
            th,
            b["session"]["id"],
            r.json()["version"],
            [
                {"exam_question_id": q["2a"], "awarded_marks": "3"},
                {"exam_question_id": q["2b"], "not_attempted": True},
            ],
        )
        r = await api.client.post(
            f"/api/v1/sessions/{b['session']['id']}:submit",
            headers={**th, "If-Match": str(r.json()["version"])},
        )
        assert r.status_code == 200
        ai = (
            await api.client.get(f"/api/v1/exams/{exam_id}/reports/ai-agreement", headers=admin_h)
        ).json()
        assert ai["suggestions"] == 2 and ai["failed"] == 1
        assert ai["modified"] == 1 and ai["rejected"] == 1 and ai["accept_rate"] == "0.00"
        assert ai["compared"] == 2
        # Q1: AI 4 vs final 3 → 1; Q2a: AI 3 vs final 3 → 0
        assert ai["mean_abs_diff"] == "0.50" and ai["exact_rate"] == "50.00"
    finally:
        ai_evaluate.providers_override = None
