"""Phase 8: AI suggestions end to end with deterministic providers (synthetic data).

Proves: suggestions are stored as suggestions only; marks are written only by a teacher's
accept/modify; invalid model output fails the suggestion; outages retry; policy (allow-list,
hosted approval) is enforced; isolation at API and database level."""

from __future__ import annotations

import json
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from app.ai.circuit import CIRCUIT
from app.ai.providers.base import AIProviders, OcrLine
from app.db.session import Database, build_sessionmaker
from app.jobs import ai_evaluate
from app.jobs.runner import JobRunner
from tests.conftest import ApiEnv, requires_db
from tests.integration.test_workspace_api import assigned, leaf_ids, open_
from tests.support.ai_fakes import FakeOCR, FakeText, FakeVision, fake_providers

pytestmark = [pytest.mark.db, requires_db]

ANSWERS = {
    "1": "A stack is LIFO: last in first out. push and pop.",
    "2a": "binary search halves the interval",
    "2b": "[no answer]",
}
RUBRICS = {
    "1": [
        {"id": "R1", "description": "LIFO order", "marks": "2"},
        {"id": "R2", "description": "push pop operations", "marks": "2"},
    ],
    "2a": [{"id": "R1", "description": "halves search interval", "marks": "3"}],
    "2b": [{"id": "R1", "description": "logarithmic complexity", "marks": "3"}],
}


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


@pytest.fixture(autouse=True)
def providers() -> Iterator[AIProviders]:
    p = fake_providers(FakeVision(answers=ANSWERS), FakeText())
    ai_evaluate.providers_override = p
    CIRCUIT.success()
    yield p
    ai_evaluate.providers_override = None
    CIRCUIT.success()


@pytest.fixture(autouse=True)
async def empty_queue(api: ApiEnv) -> None:
    async with api.engine.begin() as conn:
        await conn.execute(
            text(
                "update public.jobs set status = 'cancelled' where status in ('queued', 'running')"
            )
        )


def runner(api: ApiEnv) -> JobRunner:
    return JobRunner(Database(build_sessionmaker(api.engine)), api.storage, api.app.state.settings)


async def ai_exam(
    api: ApiEnv, admin_h: dict[str, str], *, teacher_trigger: bool = True
) -> tuple[str, list[str], Any, dict[str, str], list[dict[str, Any]], dict[str, Any]]:
    exam_id, subs, teacher, th, mine = await assigned(api, admin_h)
    r = await api.client.patch(
        f"/api/v1/exams/{exam_id}",
        headers=admin_h,
        json={"ai_enabled": True, "teacher_can_trigger_ai": teacher_trigger},
    )
    assert r.status_code == 200, r.text
    b = await open_(api, th, mine[0]["id"])
    for number, qid in leaf_ids(b).items():
        if number not in RUBRICS:
            continue
        r = await api.client.post(
            f"/api/v1/exams/{exam_id}/questions/{qid}/marking-schemes",
            headers=admin_h,
            json={"model_answer": "synthetic", "rubric": RUBRICS[number]},
        )
        assert r.status_code == 201, r.text
    return exam_id, subs, teacher, th, mine, b


async def count(api: ApiEnv, sql: str, **p: Any) -> int:
    async with api.engine.connect() as conn:
        return int((await conn.execute(text(sql), p)).scalar() or 0)


async def suggestions(api: ApiEnv, h: dict[str, str], sub: str) -> dict[str, dict[str, Any]]:
    r = await api.client.get(f"/api/v1/submissions/{sub}/ai-evaluations", headers=h)
    assert r.status_code == 200, r.text
    return {s["exam_question_id"]: s for s in r.json()}


async def test_suggestions_never_become_marks_without_the_teacher(
    api: ApiEnv, admin_h: dict[str, str], providers: AIProviders
) -> None:
    _, subs, _, th, _, b = await ai_exam(api, admin_h)
    q = leaf_ids(b)
    assert b["ai_enabled"] is True and b["ai_can_request"] is True

    r = await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=th, json={})
    assert r.status_code == 202 and r.json()["queued"] is True
    marks_before = await count(api, "select count(*) from public.question_marks")
    assert await runner(api).run_until_idle() == 1
    assert await count(api, "select count(*) from public.question_marks") == marks_before

    s = await suggestions(api, th, subs[0])
    assert s[q["1"]]["status"] == "completed" and s[q["1"]]["suggested_marks"] == "4.00"
    assert s[q["1"]]["decision"] == "pending" and s[q["1"]]["prompt_version"] == "grade-v1"
    assert s[q["1"]]["regions"] and "uncertain_mapping" in s[q["1"]]["flags"]  # no OCR
    assert s[q["2a"]]["suggested_marks"] == "3.00"
    assert s[q["2b"]]["status"] == "failed" and "no answer" in s[q["2b"]]["error"]
    # Payload minimization: the register number never reaches the model.
    assert isinstance(providers.text, FakeText)
    assert all(b["register_number"] not in p for p in providers.text.prompts)

    # Accept: written as the teacher, linked, versioned, history, audit.
    version = b["session"]["version"]
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['1']]['id']}:accept",
        headers=th,
        json={"batch_id": str(uuid.uuid4())},
    )
    assert r.status_code == 428
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['1']]['id']}:accept",
        headers={**th, "If-Match": str(version)},
        json={"batch_id": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.text
    marks = {m["exam_question_id"]: m for m in r.json()["marks"]}
    assert marks[q["1"]]["awarded_marks"] == "4.00" and marks[q["1"]]["source"] == "ai_accepted"
    version = r.json()["version"]
    again = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['1']]['id']}:accept",
        headers={**th, "If-Match": str(version)},
        json={"batch_id": str(uuid.uuid4())},
    )
    assert again.status_code == 409  # decided once

    # Modify: teacher's own value, AI source recorded as modified.
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['2a']]['id']}:modify",
        headers={**th, "If-Match": str(version)},
        json={"batch_id": str(uuid.uuid4()), "awarded_marks": "2.5", "comment": "partly"},
    )
    assert r.status_code == 200, r.text
    marks = {m["exam_question_id"]: m for m in r.json()["marks"]}
    assert marks[q["2a"]]["awarded_marks"] == "2.50" and marks[q["2a"]]["source"] == "ai_modified"
    # Failed suggestions cannot be decided.
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['2b']]['id']}:reject", headers=th, json={}
    )
    assert r.status_code == 409

    assert (
        await count(
            api,
            "select count(*) from public.question_mark_history where session_id = :s "
            "and source in ('ai_accepted', 'ai_modified')",
            s=b["session"]["id"],
        )
        == 2
    )
    assert (
        await count(
            api,
            "select count(*) from public.audit_logs "
            "where action in ('ai.accepted', 'ai.modified', 'ai.trigger') "
            "and (entity_id = :s or entity_id = :sub)",
            s=b["session"]["id"],
            sub=subs[0],
        )
        == 3
    )
    s = await suggestions(api, admin_h, subs[0])
    assert s[q["1"]]["decision"] == "accepted" and s[q["2a"]]["decision"] == "modified"


async def test_reject_writes_no_mark_and_other_teachers_see_nothing(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    _, subs, _, th, _, b = await ai_exam(api, admin_h)
    q = leaf_ids(b)
    r = await api.client.post(
        f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={}
    )
    assert r.status_code == 202
    await runner(api).run_until_idle()
    s = await suggestions(api, th, subs[0])
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['1']]['id']}:reject",
        headers=th,
        json={"reason": "wrong page"},
    )
    assert r.status_code == 204
    assert (
        await count(
            api,
            "select count(*) from public.question_marks where session_id = :s",
            s=b["session"]["id"],
        )
        == 0
    )

    other = await api.user("teacher")
    oh = api.headers(other)
    assert (
        await api.client.get(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=oh)
    ).status_code == 404
    assert (
        await api.client.get(f"/api/v1/ai-evaluations/{s[q['2a']]['id']}", headers=oh)
    ).status_code == 404
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['2a']]['id']}:accept",
        headers={**oh, "If-Match": "1"},
        json={"batch_id": str(uuid.uuid4())},
    )
    assert r.status_code == 404
    assert (
        await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=oh, json={})
    ).status_code == 404

    # Database level: no direct inserts, no links to another question's suggestion.
    async with api.engine.connect() as conn:
        await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": b["session"]["teacher_id"]})},
        )
        await conn.execute(text("set local role authenticated"))
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text(
                    "insert into public.ai_evaluations (submission_id, exam_question_id, "
                    "marking_scheme_id, provider, model, prompt_version, max_marks) "
                    "select submission_id, exam_question_id, marking_scheme_id, 'x', 'x', 'x', 1 "
                    "from public.ai_evaluations where id = :i"
                ),
                {"i": s[q["2a"]]["id"]},
            )
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="does not belong"):
            await conn.execute(
                text(
                    "insert into public.question_marks (session_id, exam_question_id, "
                    "awarded_marks, source, ai_evaluation_id) values (:s, :q, 1, 'ai_accepted', :a)"
                ),
                {"s": b["session"]["id"], "q": q["1"], "a": s[q["2a"]]["id"]},
            )


async def test_invalid_output_fails_the_suggestion(
    api: ApiEnv, admin_h: dict[str, str], providers: AIProviders
) -> None:
    _, subs, _, th, _, b = await ai_exam(api, admin_h)
    assert isinstance(providers.text, FakeText)
    providers.text.fixed = {
        "suggested_marks": 99,
        "confidence": 0.9,
        "explanation": "x",
        "step_analysis": [],
        "flags": [],
    }
    await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={})
    await runner(api).run_until_idle()
    s = await suggestions(api, th, subs[0])
    q = leaf_ids(b)
    assert s[q["1"]]["status"] == "failed" and "exceeds the maximum" in s[q["1"]]["error"]
    assert s[q["1"]]["suggested_marks"] is None


async def test_outage_retries_and_mapping_uses_ocr(
    api: ApiEnv, admin_h: dict[str, str], providers: AIProviders
) -> None:
    _, subs, _, th, _, b = await ai_exam(api, admin_h)
    assert isinstance(providers.vision, FakeVision)
    providers.vision.down = True
    await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={})
    await runner(api).run_once()
    async with api.engine.connect() as conn:
        job = (
            await conn.execute(
                text(
                    "select status, attempts, last_error from public.jobs "
                    "where type = 'ai_evaluate_submission' and payload ->> 'submission_id' = :s"
                ),
                {"s": subs[0]},
            )
        ).one()
    assert job.status == "queued" and job.attempts == 1 and "unavailable" in job.last_error.lower()

    # Server back, with OCR locating question 1 on page 1.
    providers.vision.down = False
    ai_evaluate.providers_override = AIProviders(
        "ollama",
        FakeOCR(
            pages=[
                [
                    OcrLine("1. Define a stack", (0.05, 0.2, 0.5, 0.23), 0.97),
                    OcrLine("2(a) binary search", (0.05, 0.6, 0.5, 0.63), 0.95),
                ]
            ]
        ),
        providers.vision,
        providers.text,
    )
    CIRCUIT.success()
    async with api.engine.begin() as conn:
        await conn.execute(text("update public.jobs set run_after = now() where status = 'queued'"))
    await runner(api).run_until_idle()
    s = await suggestions(api, th, subs[0])
    q1 = s[leaf_ids(b)["1"]]
    assert q1["status"] == "completed" and "uncertain_mapping" not in q1["flags"]
    assert q1["regions"] == [{"page": 1, "bbox": [0.0, 0.19, 1.0, 0.6]}]


async def test_policy_and_permissions(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam_id, subs, _, th, _, _ = await ai_exam(api, admin_h, teacher_trigger=False)
    r = await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=th, json={})
    assert r.status_code == 403
    r = await api.client.post(f"/api/v1/exams/{exam_id}/ai-evaluations:bulk", headers=th)
    assert r.status_code == 403
    r = await api.client.post(f"/api/v1/exams/{exam_id}/ai-evaluations:bulk", headers=admin_h)
    assert r.status_code == 200 and r.json() == {"queued": 1, "skipped": 0}

    # Allow-list: removing the provider makes the job fail permanently, no rows created.
    r = await api.client.put(
        "/api/v1/settings/ai", headers=admin_h, json={"allowed_providers": ["institution"]}
    )
    assert r.status_code == 200
    await runner(api).run_until_idle()
    async with api.engine.connect() as conn:
        job = (
            await conn.execute(
                text(
                    "select status, last_error from public.jobs "
                    "where type = 'ai_evaluate_submission' and payload ->> 'submission_id' = :s "
                    "order by created_at desc limit 1"
                ),
                {"s": subs[0]},
            )
        ).one()
    assert job.status == "failed" and "allow-list" in job.last_error
    assert (await suggestions(api, admin_h, subs[0])) == {}

    # Hosted processing needs the approval record.
    r = await api.client.put(
        "/api/v1/settings/ai", headers=admin_h, json={"allowed_providers": ["hosted"]}
    )
    assert r.status_code == 422
    approval = {
        "approver": "Synthetic Principal",
        "approved_on": "2026-11-01",
        "reference": "GB-2026-14",
        "provider": "Example AI",
        "no_training_no_retention": True,
    }
    r = await api.client.put(
        "/api/v1/settings/ai",
        headers=admin_h,
        json={"allowed_providers": ["ollama", "hosted"], "hosted_approval": approval},
    )
    assert r.status_code == 200
    st = (await api.client.get("/api/v1/ai/status", headers=admin_h)).json()
    assert (
        st["configured"] is True
        and st["allowed"] is True
        and st["hosted_approval_recorded"] is True
    )
    assert st["reachable"] is True
    assert (await api.client.get("/api/v1/ai/status", headers=th)).status_code == 403
    assert (
        await api.client.put("/api/v1/settings/ai", headers=th, json={"allowed_providers": []})
    ).status_code == 403
    r = await api.client.put(
        "/api/v1/settings/ai",
        headers=admin_h,
        json={"allowed_providers": ["ollama", "institution"]},
    )
    assert r.status_code == 200

    # AI disabled for the exam.
    await api.client.patch(f"/api/v1/exams/{exam_id}", headers=admin_h, json={"ai_enabled": False})
    r = await api.client.post(
        f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={}
    )
    assert r.status_code == 409 and r.json()["error"]["code"] == "AI_DISABLED"


async def test_result_detail_shows_ai_decisions(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, subs, _, th, _, b = await ai_exam(api, admin_h)
    q = leaf_ids(b)
    await api.client.post(f"/api/v1/submissions/{subs[0]}/ai-evaluations", headers=admin_h, json={})
    await runner(api).run_until_idle()
    s = await suggestions(api, th, subs[0])
    r = await api.client.post(
        f"/api/v1/ai-evaluations/{s[q['1']]['id']}:accept",
        headers={**th, "If-Match": str(b["session"]["version"])},
        json={"batch_id": str(uuid.uuid4())},
    )
    version = r.json()["version"]
    r = await api.client.put(
        f"/api/v1/sessions/{b['session']['id']}/marks",
        headers={**th, "If-Match": str(version)},
        json={
            "batch_id": str(uuid.uuid4()),
            "marks": [
                {"exam_question_id": q["2a"], "awarded_marks": "1"},
                {"exam_question_id": q["2b"], "not_attempted": True},
            ],
        },
    )
    r = await api.client.post(
        f"/api/v1/sessions/{b['session']['id']}:submit",
        headers={**th, "If-Match": str(r.json()["version"])},
    )
    assert r.status_code == 200, r.text
    detail = (
        await api.client.get(f"/api/v1/results/{r.json()['result_id']}", headers=admin_h)
    ).json()
    decisions = {a["exam_question_id"]: a["decision"] for a in detail["ai_suggestions"]}
    assert decisions[q["1"]] == "accepted"
