"""Phase 2: exams, lifecycle, structure and marking schemes (API + database guarantees)."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from tests.conftest import ApiEnv, requires_db

pytestmark = [pytest.mark.db, requires_db]

BASE = "/api/v1/exams"


def exam_body(**overrides: Any) -> dict[str, Any]:
    body: dict[str, Any] = {
        "code": f"CS301-ESE-{uuid.uuid4().hex[:6]}",
        "title": "Data Structures — End Semester",
        "course_code": "CS301",
        "course_name": "Data Structures",
        "academic_year": "2026-27",
        "semester": "S5",
        "class_name": "S5 CSE A",
        "exam_date": "2026-12-15",
        "duration_minutes": 180,
        "total_max_marks": "30",
        "pass_marks": "12",
    }
    body.update(overrides)
    return body


def structure_body() -> dict[str, Any]:
    """Section A: Q1 2 + Q2 (2a 3, 2b 5) = 10. Section B: answer any 2 of 3 x 10 = 20."""
    return {
        "sections": [
            {
                "label": "A",
                "title": "Short answers",
                "max_marks": "10",
                "questions": [
                    {"number": "1", "max_marks": "2", "question_text": "Define a stack."},
                    {
                        "number": "2",
                        "max_marks": "8",
                        "children": [
                            {"number": "2a", "max_marks": "3"},
                            {"number": "2b", "max_marks": "5"},
                        ],
                    },
                ],
            },
            {
                "label": "B",
                "max_marks": "20",
                "required_answers": 2,
                "choice_rule": "best_n",
                "questions": [
                    {"number": "3", "max_marks": "10"},
                    {"number": "4", "max_marks": "10"},
                    {"number": "5", "max_marks": "10"},
                ],
            },
        ]
    }


async def make_exam(api: ApiEnv, admin_headers: dict[str, str], **overrides: Any) -> dict[str, Any]:
    r = await api.client.post(BASE, headers=admin_headers, json=exam_body(**overrides))
    assert r.status_code == 201, r.text
    return dict(r.json())


async def with_structure(api: ApiEnv, h: dict[str, str]) -> tuple[dict[str, Any], dict[str, Any]]:
    exam = await make_exam(api, h)
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=h, json=structure_body())
    assert r.status_code == 200, r.text
    return exam, r.json()


def find_question(structure: dict[str, Any], number: str) -> dict[str, Any]:
    def walk(qs: list[dict[str, Any]]) -> dict[str, Any] | None:
        for q in qs:
            if q["number"] == number:
                return q
            found = walk(q["children"])
            if found:
                return found
        return None

    for s in structure["sections"]:
        q = walk(s["questions"])
        if q:
            return q
    raise AssertionError(number)


@pytest.fixture
async def admin_h(api: ApiEnv) -> dict[str, str]:
    return api.headers(await api.user("admin"))


# --------------------------------------------------------------------------- create / list


async def test_create_exam(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam = await make_exam(api, admin_h)
    assert exam["status"] == "draft"
    assert exam["valuation_mode"] == "single"
    assert exam["marks_step"] == "0.50"
    assert exam["total_max_marks"] == "30.00"
    assert exam["duration_minutes"] == 180 and exam["class_name"] == "S5 CSE A"
    async with api.engine.connect() as conn:
        action = (
            await conn.execute(
                text("select action from public.audit_logs where entity_id = :id"),
                {"id": exam["id"]},
            )
        ).scalar()
    assert action == "exam.create"


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"academic_year": "2026"}, "academic_year"),
        ({"academic_year": "2026-28"}, "consecutive"),
        ({"total_max_marks": "30.3"}, "multiple of the marking step"),
        ({"pass_marks": "40"}, "cannot exceed"),
        ({"total_max_marks": "0"}, "total_max_marks"),
        ({"valuation_mode": "double"}, "valuation_mode"),
        ({"title": "   "}, "title"),
        ({"duration_minutes": 0}, "duration_minutes"),
        ({"status": "published"}, "status"),
    ],
)
async def test_create_validation(
    api: ApiEnv, admin_h: dict[str, str], overrides: dict[str, Any], fragment: str
) -> None:
    r = await api.client.post(BASE, headers=admin_h, json=exam_body(**overrides))
    assert r.status_code == 422, r.text
    assert fragment in r.text


async def test_duplicate_code(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam = await make_exam(api, admin_h)
    r = await api.client.post(BASE, headers=admin_h, json=exam_body(code=exam["code"].lower()))
    assert r.status_code == 409


async def test_list_filters(api: ApiEnv, admin_h: dict[str, str]) -> None:
    tag = uuid.uuid4().hex[:6]
    a = await make_exam(api, admin_h, title=f"{tag} Alpha", academic_year="2025-26")
    await make_exam(api, admin_h, title=f"{tag} Beta")
    r = await api.client.get(f"{BASE}?q={tag}&sort=title", headers=admin_h)
    assert [e["title"] for e in r.json()["items"]] == [f"{tag} Alpha", f"{tag} Beta"]
    r = await api.client.get(f"{BASE}?q={tag}&academic_year=2025-26", headers=admin_h)
    assert [e["id"] for e in r.json()["items"]] == [a["id"]]
    r = await api.client.get(f"{BASE}?q={tag}&status=published", headers=admin_h)
    assert r.json()["total"] == 0
    assert (await api.client.get(f"{BASE}?sort=nope", headers=admin_h)).status_code == 422


async def test_teacher_has_no_exam_access(api: ApiEnv, admin_h: dict[str, str]) -> None:
    """Admin-only endpoints: 403. Shared read endpoints: 404 unless the teacher is assigned."""
    exam = await make_exam(api, admin_h)
    th = api.headers(await api.user("teacher"))
    eid = exam["id"]
    forbidden = [
        ("GET", BASE, None),
        ("POST", BASE, exam_body()),
        ("PATCH", f"{BASE}/{eid}", {"title": "x"}),
        ("POST", f"{BASE}/{eid}:publish", None),
        ("PUT", f"{BASE}/{eid}/structure", structure_body()),
    ]
    for method, path, body in forbidden:
        r = await api.client.request(method, path, headers=th, json=body)
        assert r.status_code == 403, (method, path, r.status_code)
    for path in (
        f"{BASE}/{eid}",
        f"{BASE}/{eid}/structure",
        f"{BASE}/{eid}/marking-schemes/active",
    ):
        r = await api.client.get(path, headers=th)
        assert r.status_code == 404, (path, r.status_code)


async def test_unknown_exam_404(api: ApiEnv, admin_h: dict[str, str]) -> None:
    r = await api.client.get(f"{BASE}/{uuid.uuid4()}", headers=admin_h)
    assert r.status_code == 404


# ------------------------------------------------------------------------------- structure


async def test_structure_roundtrip_and_readiness(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam, structure = await with_structure(api, admin_h)
    assert structure["editable"] is True
    assert structure["sections_total"] == "30.00"
    assert structure["ready_to_publish"] is True and structure["problems"] == []
    q2 = find_question(structure, "2")
    assert [c["number"] for c in q2["children"]] == ["2a", "2b"]
    got = await api.client.get(f"{BASE}/{exam['id']}/structure", headers=admin_h)
    assert got.json() == structure


async def test_incomplete_structure_saves_but_is_not_ready(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam = await make_exam(api, admin_h)
    body = {
        "sections": [
            {"label": "A", "max_marks": "10", "questions": [{"number": "1", "max_marks": "5"}]}
        ]
    }
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 200
    messages = " | ".join(p["message"] for p in r.json()["problems"])
    assert "Section A is worth 10" in messages and "exam total is 30" in messages
    r = await api.client.post(f"{BASE}/{exam['id']}:publish", headers=admin_h)
    assert r.status_code == 409
    assert r.json()["error"]["code"] == "INVALID_STATE"
    assert len(r.json()["error"]["details"]) == 2


@pytest.mark.parametrize(
    ("mutate", "fragment"),
    [
        (
            lambda b: b["sections"][0]["questions"][1]["children"][1].update(max_marks="4"),
            "sub-questions add up to 7",
        ),
        (lambda b: b["sections"][1]["questions"][0].update(number="2A"), "Duplicate question"),
        (lambda b: b["sections"][1].update(label="a"), "Duplicate section label"),
        (lambda b: b["sections"][0]["questions"][0].update(max_marks="1.25"), "multiple of 0.5"),
        (lambda b: b["sections"][1].update(required_answers=5), "Answer any N"),
    ],
)
async def test_structure_invariants(
    api: ApiEnv, admin_h: dict[str, str], mutate: Any, fragment: str
) -> None:
    exam = await make_exam(api, admin_h)
    body = structure_body()
    mutate(body)
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 422
    assert fragment in r.text


async def test_structure_update_keeps_ids_and_moves_questions(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam, s1 = await with_structure(api, admin_h)
    q3 = find_question(s1, "3")
    body = structure_body()
    # Keep section B and question 3 by id; move question 3 to section A as a sub-question.
    body["sections"][1]["id"] = s1["sections"][1]["id"]
    body["sections"][1]["questions"][0]["id"] = q3["id"]
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 200
    assert find_question(r.json(), "3")["id"] == q3["id"]
    assert r.json()["sections"][1]["id"] == s1["sections"][1]["id"]

    body = structure_body()
    body["sections"][0]["questions"][1]["children"].append(
        {"id": q3["id"], "number": "2c", "max_marks": "2"}
    )
    body["sections"][0]["questions"][1]["max_marks"] = "10"
    body["sections"][0]["max_marks"] = "12"
    body["sections"][1]["questions"] = body["sections"][1]["questions"][1:]
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 200, r.text
    assert find_question(r.json(), "2c")["id"] == q3["id"]


async def test_structure_rejects_foreign_ids(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, other = await with_structure(api, admin_h)
    exam = await make_exam(api, admin_h)
    body = structure_body()
    body["sections"][0]["questions"][0]["id"] = find_question(other, "1")["id"]
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 422
    assert "Unknown question id" in r.text


async def test_removing_question_removes_its_schemes_in_draft(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam, s1 = await with_structure(api, admin_h)
    q1 = find_question(s1, "1")
    r = await api.client.post(
        f"{BASE}/{exam['id']}/questions/{q1['id']}/marking-schemes",
        headers=admin_h,
        json={"model_answer": "LIFO structure"},
    )
    assert r.status_code == 201
    body = structure_body()
    body["sections"][0]["questions"][0]["number"] = "1x"  # replaced, not kept
    r = await api.client.put(f"{BASE}/{exam['id']}/structure", headers=admin_h, json=body)
    assert r.status_code == 200
    async with api.engine.connect() as conn:
        left = (
            await conn.execute(
                text("select count(*) from public.marking_schemes where exam_question_id = :q"),
                {"q": q1["id"]},
            )
        ).scalar()
    assert left == 0


# ------------------------------------------------------------------------------- lifecycle


async def test_lifecycle(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam, _ = await with_structure(api, admin_h)
    eid = exam["id"]
    assert (
        await api.client.post(f"{BASE}/{eid}:start-evaluation", headers=admin_h)
    ).status_code == 409
    r = await api.client.post(f"{BASE}/{eid}:publish", headers=admin_h)
    assert r.status_code == 200 and r.json()["status"] == "published"

    # Structure and structural fields are locked after publishing.
    r = await api.client.put(f"{BASE}/{eid}/structure", headers=admin_h, json=structure_body())
    assert r.status_code == 409
    r = await api.client.patch(f"{BASE}/{eid}", headers=admin_h, json={"total_max_marks": "40"})
    assert r.status_code == 409 and r.json()["error"]["details"][0]["field"] == "total_max_marks"
    r = await api.client.patch(f"{BASE}/{eid}", headers=admin_h, json={"title": "Renamed paper"})
    assert r.status_code == 200 and r.json()["title"] == "Renamed paper"

    r = await api.client.post(f"{BASE}/{eid}:unpublish", headers=admin_h)
    assert r.json()["status"] == "draft"
    await api.client.post(f"{BASE}/{eid}:publish", headers=admin_h)
    r = await api.client.post(f"{BASE}/{eid}:start-evaluation", headers=admin_h)
    assert r.json()["status"] == "evaluating"
    assert (await api.client.post(f"{BASE}/{eid}:archive", headers=admin_h)).status_code == 409
    assert (await api.client.post(f"{BASE}/{eid}:unpublish", headers=admin_h)).status_code == 409

    async with api.engine.connect() as conn:
        actions = (
            (
                await conn.execute(
                    text(
                        "select action from public.audit_logs where exam_id = :e "
                        "order by occurred_at"
                    ),
                    {"e": eid},
                )
            )
            .scalars()
            .all()
        )
    assert actions == [
        "exam.create",
        "exam.structure_replace",
        "exam.publish",
        "exam.update",
        "exam.unpublish",
        "exam.publish",
        "exam.start_evaluation",
    ]


async def test_archived_is_read_only(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam = await make_exam(api, admin_h)
    r = await api.client.post(f"{BASE}/{exam['id']}:archive", headers=admin_h)
    assert r.json()["status"] == "archived"
    r = await api.client.patch(f"{BASE}/{exam['id']}", headers=admin_h, json={"title": "X"})
    assert r.status_code == 409
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="archived exams are read-only"):
            await conn.execute(
                text("update public.exams set title = 'x' where id = :id"), {"id": exam["id"]}
            )


async def test_marks_step_change_revalidates_structure(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam, _ = await with_structure(api, admin_h)
    r = await api.client.patch(f"{BASE}/{exam['id']}", headers=admin_h, json={"marks_step": "2"})
    assert r.status_code == 422
    assert "multiple of 2" in r.text


# ------------------------------------------------------------------------- marking schemes


async def test_scheme_versions(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam, s = await with_structure(api, admin_h)
    q = find_question(s, "2b")
    url = f"{BASE}/{exam['id']}/questions/{q['id']}/marking-schemes"
    v1 = {
        "model_answer": "Insertion at rear, deletion at front.",
        "rubric": [
            {"id": "r1", "description": "Defines enqueue", "marks": "2", "keywords": ["enqueue"]},
            {"id": "r2", "description": "Defines dequeue", "marks": "3", "keywords": []},
        ],
        "alternative_methods": [{"description": "Circular array implementation"}],
    }
    r = await api.client.post(url, headers=admin_h, json=v1)
    assert r.status_code == 201, r.text
    assert r.json()["version"] == 1 and r.json()["is_active"] is True
    r = await api.client.post(url, headers=admin_h, json={**v1, "evaluator_notes": "Be lenient"})
    assert r.json()["version"] == 2
    versions = (await api.client.get(url, headers=admin_h)).json()
    assert [(v["version"], v["is_active"]) for v in versions] == [(2, True), (1, False)]

    active = (
        await api.client.get(f"{BASE}/{exam['id']}/marking-schemes/active", headers=admin_h)
    ).json()
    numbers = [a["number"] for a in active]
    assert numbers == ["1", "2a", "2b", "3", "4", "5"]  # leaf questions only
    by_number = {a["number"]: a for a in active}
    assert by_number["2b"]["scheme"]["version"] == 2 and by_number["1"]["scheme"] is None

    structure = (await api.client.get(f"{BASE}/{exam['id']}/structure", headers=admin_h)).json()
    assert find_question(structure, "2b")["has_active_scheme"] is True


@pytest.mark.parametrize(
    ("number", "body", "status", "fragment"),
    [
        ("2", {"model_answer": "x"}, 422, "has sub-questions"),
        (
            "2b",
            {"rubric": [{"id": "r1", "description": "d", "marks": "4"}]},
            422,
            "add up to 4.00, but question 2b is worth 5.00",
        ),
        ("2b", {}, 422, "Provide a model answer"),
        (
            "2b",
            {
                "rubric": [
                    {"id": "r1", "description": "a", "marks": "2"},
                    {"id": "R1", "description": "b", "marks": "3"},
                ]
            },
            422,
            "unique",
        ),
    ],
)
async def test_scheme_validation(
    api: ApiEnv,
    admin_h: dict[str, str],
    number: str,
    body: dict[str, Any],
    status: int,
    fragment: str,
) -> None:
    exam, s = await with_structure(api, admin_h)
    q = find_question(s, number)
    r = await api.client.post(
        f"{BASE}/{exam['id']}/questions/{q['id']}/marking-schemes", headers=admin_h, json=body
    )
    assert r.status_code == status, r.text
    assert fragment in r.text


async def test_scheme_question_must_belong_to_exam(api: ApiEnv, admin_h: dict[str, str]) -> None:
    _, other = await with_structure(api, admin_h)
    exam = await make_exam(api, admin_h)
    q = find_question(other, "1")
    r = await api.client.post(
        f"{BASE}/{exam['id']}/questions/{q['id']}/marking-schemes",
        headers=admin_h,
        json={"model_answer": "x"},
    )
    assert r.status_code == 404


# ---------------------------------------------------------------------- database guarantees


async def test_db_rejects_inconsistent_tree_and_locked_structure(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    exam, s = await with_structure(api, admin_h)
    q2 = find_question(s, "2")
    async with api.engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(
            text(
                "update public.exam_questions set max_marks = 4 where number = '2b' "
                "and exam_id = :e"
            ),
            {"e": exam["id"]},
        )
        with pytest.raises(DBAPIError, match="sub-questions of 2 add up to 7"):
            await tx.commit()
    async with api.engine.connect() as conn:
        tx = await conn.begin()
        q2b_id = find_question(s, "2b")["id"]
        await conn.execute(
            text(
                "insert into public.exam_questions (exam_id, section_id, parent_id, number, "
                "display_order, max_marks) values (:e, :s, :p, '2bi', 99, 5)"
            ),
            {"e": exam["id"], "s": s["sections"][0]["id"], "p": q2b_id},
        )
        await conn.execute(
            text(
                "insert into public.exam_questions (exam_id, section_id, parent_id, number, "
                "display_order, max_marks) values (:e, :s, (select id from public.exam_questions "
                "where number = '2bi' and exam_id = :e), '2bix', 100, 5)"
            ),
            {"e": exam["id"], "s": s["sections"][0]["id"]},
        )
        with pytest.raises(DBAPIError, match="nested more than 3 levels"):
            await tx.commit()

    await api.client.post(f"{BASE}/{exam['id']}:publish", headers=admin_h)
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="only be changed while the exam is a draft"):
            await conn.execute(
                text("update public.exam_questions set question_text = 'x' where id = :q"),
                {"q": q2["id"]},
            )


async def test_db_scheme_versions_are_immutable(api: ApiEnv, admin_h: dict[str, str]) -> None:
    exam, s = await with_structure(api, admin_h)
    q = find_question(s, "1")
    r = await api.client.post(
        f"{BASE}/{exam['id']}/questions/{q['id']}/marking-schemes",
        headers=admin_h,
        json={"model_answer": "Original"},
    )
    scheme_id = r.json()["id"]
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="immutable"):
            await conn.execute(
                text("update public.marking_schemes set model_answer = 'Changed' where id = :i"),
                {"i": scheme_id},
            )
    await api.client.post(f"{BASE}/{exam['id']}:publish", headers=admin_h)
    async with api.engine.connect() as conn:
        with pytest.raises(DBAPIError, match="only be removed while the exam is a draft"):
            await conn.execute(
                text("delete from public.marking_schemes where id = :i"), {"i": scheme_id}
            )


async def test_teacher_cannot_read_exam_tables_directly(
    api: ApiEnv, admin_h: dict[str, str]
) -> None:
    import json

    await with_structure(api, admin_h)
    teacher = await api.user("teacher")
    async with api.engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(
            text("select set_config('request.jwt.claims', :c, true)"),
            {"c": json.dumps({"sub": str(teacher.id)})},
        )
        await conn.execute(text("set local role authenticated"))
        for table in ("exams", "exam_sections", "exam_questions", "marking_schemes"):
            count = (await conn.execute(text(f"select count(*) from public.{table}"))).scalar()  # noqa: S608
            assert count == 0, table
        await tx.rollback()
