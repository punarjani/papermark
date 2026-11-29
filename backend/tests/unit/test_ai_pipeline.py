"""AI pipeline units: strict output validation, prompts, providers (mocked HTTP), question
mapping, flags, circuit breaker, and static proof that AI code never writes marks."""

from __future__ import annotations

import ast
import base64
import json
import pathlib
from decimal import Decimal
from typing import Any

import httpx
import pytest

from app.ai.circuit import Circuit
from app.ai.errors import AIOutputInvalid, AIUnavailable
from app.ai.pipeline.extract import (
    Region,
    crop_regions,
    display_bbox_to_unrotated,
    display_to_unrotated,
)
from app.ai.pipeline.grade import QuestionTask, suggest
from app.ai.pipeline.schema import validate_grade
from app.ai.pipeline.segment import PageLines, regions_for
from app.ai.policy import approval_is_valid
from app.ai.prompts import v1
from app.ai.providers.base import OcrLine
from app.ai.providers.openai_compat import Ollama, OpenAICompatible, _parse_json
from tests.support.ai_fakes import FakeText, FakeVision, keyword_grade
from tests.support.pdfs import make_pdf

RUBRIC = [
    {"id": "R1", "description": "states Newton's second law", "marks": "2"},
    {"id": "R2", "description": "computes acceleration correctly", "marks": "2"},
]


def good(**kw: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "suggested_marks": 3.5,
        "confidence": 0.8,
        "explanation": "Law stated; arithmetic slip.",
        "step_analysis": [
            {"rubric_id": "R1", "awarded": 2, "reason": "stated"},
            {"rubric_id": "r2", "awarded": 1.5, "reason": "slip"},
        ],
        "alternative_method": False,
        "flags": [],
    }
    base.update(kw)
    return base


def check(raw: dict[str, Any]) -> Any:
    return validate_grade(raw, max_marks=Decimal("4"), step=Decimal("0.5"), rubric=RUBRIC)


# ------------------------------------------------------------------------------- schema


def test_valid_output_is_accepted() -> None:
    out = check(good())
    assert out.suggested_marks == Decimal("3.5") and len(out.step_analysis) == 2


@pytest.mark.parametrize(
    ("raw", "message"),
    [
        (good(suggested_marks=4.5), "exceeds the maximum"),
        (good(suggested_marks=1.25), "multiple of"),
        (good(suggested_marks=-1), "validation"),
        (good(confidence=1.5), "validation"),
        (good(extra="x"), "validation"),
        (good(flags=["hacked"]), "validation"),
        (good(explanation=""), "validation"),
        (good(step_analysis=[{"rubric_id": "R9", "awarded": 1, "reason": ""}]), "unknown rubric"),
        (good(step_analysis=[{"rubric_id": "R1", "awarded": 3, "reason": ""}]), "> 2"),
        ({"suggested_marks": "lots"}, "validation"),
    ],
)
def test_malformed_output_is_rejected_not_corrected(raw: dict[str, Any], message: str) -> None:
    with pytest.raises(AIOutputInvalid, match=message):
        check(raw)


def test_json_extraction() -> None:
    assert _parse_json('```json\n{"a": 1}\n```') == {"a": 1}
    assert _parse_json('Here: {"a": 2} done') == {"a": 2}
    for bad in ("no json", "[1, 2]", '{"a": '):
        with pytest.raises(AIOutputInvalid):
            _parse_json(bad)


def test_prompt_contains_scheme_but_no_identifiers() -> None:
    text = v1.grade_user(
        number="2a",
        question_text="Find a",
        max_marks=Decimal("4"),
        step=Decimal("0.5"),
        rubric=RUBRIC,
        model_answer="F = ma",
        alternative_methods=[],
        transcription="F=ma so a=2",
    )
    assert "Newton" in text and "F=ma so a=2" in text and '"max_marks": "4"' in text
    for forbidden in ("register", "student_name", "SYN-"):
        assert forbidden not in text


# ---------------------------------------------------------------------------- providers


async def test_openai_compatible_request_and_errors() -> None:
    seen: list[dict[str, Any]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append({"auth": request.headers.get("authorization"), "body": body})
        if body["model"] == "down":
            return httpx.Response(503)
        if body["model"] == "bad":
            return httpx.Response(400, json={})
        return httpx.Response(200, json={"choices": [{"message": {"content": json.dumps(good())}}]})

    t = httpx.MockTransport(handler)
    p = OpenAICompatible("institution", "https://gpu.example.test", "k", "vlm", "llm", transport=t)
    parsed, raw = await p.complete_json("sys", "user", {"type": "object"})
    assert parsed["suggested_marks"] == 3.5 and "choices" in raw
    assert seen[0]["auth"] == "Bearer k"
    assert seen[0]["body"]["response_format"]["type"] == "json_schema"
    await p.transcribe([b"\x89PNG"], "read")
    img = seen[1]["body"]["messages"][0]["content"][1]["image_url"]["url"]
    assert img == "data:image/png;base64," + base64.b64encode(b"\x89PNG").decode()
    with pytest.raises(AIUnavailable):
        await OpenAICompatible("i", "https://x", None, "down", "down", transport=t).complete_json(
            "", "", {}
        )
    with pytest.raises(AIOutputInvalid):
        await OpenAICompatible("i", "https://x", None, "bad", "bad", transport=t).complete_json(
            "", "", {}
        )


async def test_ollama_native_api_and_unreachable_server() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert request.url.path == "/api/chat" and body["stream"] is False
        if "format" in body:
            return httpx.Response(200, json={"message": {"content": json.dumps(good())}})
        assert body["messages"][0]["images"] == [base64.b64encode(b"img").decode()]
        return httpx.Response(200, json={"message": {"content": "F = ma"}})

    o = Ollama("http://127.0.0.1:11434", "vlm", "llm", transport=httpx.MockTransport(handler))
    assert await o.transcribe([b"img"], "read") == "F = ma"
    assert (await o.complete_json("s", "u", {}))[0]["confidence"] == 0.8

    def refuse(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("refused")

    down = Ollama("http://127.0.0.1:1", "v", "t", transport=httpx.MockTransport(refuse))
    with pytest.raises(AIUnavailable):
        await down.transcribe([b"x"], "read")
    assert await down.ping() is False


# ----------------------------------------------------------------------- mapping & geometry


@pytest.mark.parametrize("rotation", [0, 90, 180, 270])
def test_display_to_unrotated_inverts_the_viewer_mapping(rotation: int) -> None:
    x, y = 0.2, 0.7
    to_display = {
        0: (x, y),
        90: (1 - y, x),
        180: (1 - x, 1 - y),
        270: (y, 1 - x),
    }[rotation]
    assert display_to_unrotated(*to_display, rotation) == pytest.approx((x, y))
    bbox = display_bbox_to_unrotated((0.1, 0.1, 0.3, 0.2), rotation)
    assert all(0 <= v <= 1 for v in bbox) and bbox[0] < bbox[2] and bbox[1] < bbox[3]


def line(text: str, y: float, x: float = 0.05, conf: float = 0.95) -> OcrLine:
    return OcrLine(text, (x, y, x + 0.5, y + 0.03), conf)


def test_question_regions_follow_markers_across_pages() -> None:
    pages = [
        PageLines(
            1,
            0,
            [
                line("Name: ______", 0.02, x=0.6),
                line("Q1. Define force", 0.1),
                line("2(a) Find a", 0.6),
            ],
        ),
        PageLines(2, 0, [line("continued working", 0.1, x=0.4), line("2 b) Explain", 0.5)]),
    ]
    leaves = {"1": None, "2a": "2", "2b": "2", "3": None}
    regions, conf = regions_for(pages, leaves)
    assert set(regions) == {"1", "2a", "2b"}  # 3 not found → caller falls back + flags
    assert [r.page for r in regions["1"]] == [1]
    assert regions["1"][0].bbox[1] == pytest.approx(0.09) and regions["1"][0].bbox[
        3
    ] == pytest.approx(0.6)
    assert [r.page for r in regions["2a"]] == [1, 2]  # spans the page break
    assert regions["2b"][0].page == 2 and regions["2b"][0].bbox[3] == 1.0
    assert 0.9 < conf["1"] <= 1


def test_leaf_without_marker_uses_parent_region() -> None:
    pages = [PageLines(1, 0, [line("Question 4", 0.2)])]
    regions, _ = regions_for(pages, {"4a": "4"})
    assert regions["4a"][0].bbox[1] == pytest.approx(0.19)


def test_crops_are_rendered_for_rotated_pages() -> None:
    pdf = make_pdf(1, size=(600, 800), rotate=90)
    crops = crop_regions(pdf, [Region(1, (0.0, 0.0, 0.5, 0.5)), Region(5, (0, 0, 1, 1))], 72)
    assert len(crops) == 1 and crops[0].startswith(b"\x89PNG")


# ------------------------------------------------------------------------- grading flow


def task() -> QuestionTask:
    return QuestionTask("q", "2a", None, Decimal("4"), Decimal("0.5"), RUBRIC, "F = ma", [])


async def test_suggest_sets_flags_and_validates() -> None:
    vision = FakeVision(
        answers={"2a": "Newton's second law states F=ma. computes acceleration correctly"}
    )
    s = await suggest(task(), [b"png"], vision, FakeText(), mapped=False, ocr_confidence=0.4)
    assert s.grade.suggested_marks == Decimal("4")
    assert s.flags == ["illegible", "uncertain_mapping"]

    low = FakeText(fixed=good(confidence=0.3, alternative_method=True))
    s = await suggest(task(), [b"png"], vision, low, mapped=True, ocr_confidence=0.9)
    assert s.flags == ["alternative_method", "low_confidence"]

    with pytest.raises(AIOutputInvalid, match="no answer"):
        await suggest(task(), [b"png"], FakeVision(), FakeText(), mapped=True, ocr_confidence=None)
    with pytest.raises(AIOutputInvalid, match="exceeds"):
        await suggest(
            task(),
            [b"png"],
            vision,
            FakeText(fixed=good(suggested_marks=9)),
            mapped=True,
            ocr_confidence=None,
        )


def test_keyword_baseline_grades_against_the_rubric() -> None:
    prompt = v1.grade_user(
        number="1",
        question_text=None,
        max_marks=Decimal("4"),
        step=Decimal("0.5"),
        rubric=RUBRIC,
        model_answer=None,
        alternative_methods=[],
        transcription="Newton second law: F = ma",
    )
    out = keyword_grade(prompt)
    assert out["suggested_marks"] == 2.0 and check(out).suggested_marks == Decimal("2")


def test_circuit_breaker_opens_after_repeated_failures() -> None:
    c = Circuit(threshold=2, cooldown_s=60)
    c.check()
    c.failure()
    c.check()
    c.failure()
    assert c.is_open
    with pytest.raises(AIUnavailable):
        c.check()
    c.success()
    assert not c.is_open


def test_hosted_approval_record_requires_every_field() -> None:
    ok = {
        "approver": "Principal",
        "approved_on": "2026-11-01",
        "reference": "GB/2026/14",
        "provider": "Example AI",
        "no_training_no_retention": True,
    }
    assert approval_is_valid(ok)
    assert not approval_is_valid({**ok, "no_training_no_retention": False})
    assert not approval_is_valid({**ok, "reference": " "})
    assert not approval_is_valid(None)


def test_no_ai_code_path_writes_marks_or_sessions() -> None:
    """Static proof (docs/05 Phase 8): AI modules never reference marks, sessions or results."""
    root = pathlib.Path(__file__).resolve().parents[2] / "app"
    files = [*list((root / "ai").rglob("*.py")), root / "jobs" / "ai_evaluate.py"]
    forbidden = (
        "QuestionMark",
        "question_marks",
        "EvaluationSession",
        "evaluation_sessions",
        "SubmissionResult",
        "submission_results",
        "apply_marks",
        "submit_session",
    )
    for f in files:
        tree = ast.parse(f.read_text(encoding="utf-8"))
        for node in ast.walk(tree):  # drop docstrings: only code counts
            body = getattr(node, "body", None)
            if (
                isinstance(body, list)
                and body
                and isinstance(body[0], ast.Expr)
                and isinstance(body[0].value, ast.Constant)
                and isinstance(body[0].value.value, str)
            ):
                body.pop(0)
        source = ast.unparse(tree)  # comments are gone too
        for word in forbidden:
            assert word not in source, f"{f.name} references {word}"


async def test_offline_agreement_harness_runs_on_the_synthetic_set() -> None:
    """The harness itself, with the deterministic keyword baseline. Real-model agreement is
    measured with `python -m scripts.ai_agreement` against Ollama or the institution server."""
    from app.ai.agreement import load, measure

    items = load()
    assert len(items) >= 12 and all("SYN" not in i.answer for i in items)
    report = await measure(items, FakeText())
    assert report.n == len(items) and report.failed == 0
    assert 0 <= report.mean_abs_error <= 1.0
    assert report.within_one_step >= 0.6  # the keyword baseline is crude; real models do better
    broken = await measure(items[:2], FakeText(fixed={"suggested_marks": 99}))
    assert broken.failed == 2 and broken.graded == 0
