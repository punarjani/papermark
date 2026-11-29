"""Offline agreement measurement (docs/05 Phase 8): grade a fixed set of synthetic, already
transcribed answers with the configured text model and compare with the teacher's marks.

Runs the same prompt, provider and strict validation as production. Reads nothing from the
database. Usage: `python -m scripts.ai_agreement` (see that script).
"""

from __future__ import annotations

import json
import pathlib
from dataclasses import dataclass
from decimal import Decimal
from typing import Any

from app.ai.errors import AIOutputInvalid, AIUnavailable
from app.ai.pipeline.schema import GRADE_JSON_SCHEMA, validate_grade
from app.ai.prompts import v1
from app.ai.providers.base import TextLLMProvider

DATASET = pathlib.Path(__file__).with_name("agreement_set.json")


@dataclass(frozen=True)
class Item:
    id: str
    number: str
    question_text: str
    max_marks: Decimal
    step: Decimal
    rubric: list[dict[str, Any]]
    model_answer: str
    answer: str
    teacher_marks: Decimal


@dataclass
class Report:
    n: int
    graded: int
    failed: int
    mean_abs_error: float
    exact: float
    within_one_step: float
    rows: list[dict[str, Any]]

    def as_dict(self) -> dict[str, Any]:
        return {
            "n": self.n,
            "graded": self.graded,
            "failed": self.failed,
            "mean_abs_error": round(self.mean_abs_error, 3),
            "exact_agreement": round(self.exact, 3),
            "within_one_step": round(self.within_one_step, 3),
        }


def load(path: pathlib.Path = DATASET) -> list[Item]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    return [
        Item(
            id=r["id"],
            number=r["number"],
            question_text=r["question_text"],
            max_marks=Decimal(r["max_marks"]),
            step=Decimal(r["step"]),
            rubric=r["rubric"],
            model_answer=r["model_answer"],
            answer=r["answer"],
            teacher_marks=Decimal(r["teacher_marks"]),
        )
        for r in raw["items"]
    ]


async def measure(items: list[Item], text: TextLLMProvider) -> Report:
    rows: list[dict[str, Any]] = []
    errors: list[Decimal] = []
    exact = near = failed = 0
    for it in items:
        try:
            parsed, _ = await text.complete_json(
                v1.GRADE_SYSTEM,
                v1.grade_user(
                    number=it.number,
                    question_text=it.question_text,
                    max_marks=it.max_marks,
                    step=it.step,
                    rubric=it.rubric,
                    model_answer=it.model_answer,
                    alternative_methods=[],
                    transcription=it.answer,
                ),
                GRADE_JSON_SCHEMA,
            )
            g = validate_grade(parsed, max_marks=it.max_marks, step=it.step, rubric=it.rubric)
        except (AIOutputInvalid, AIUnavailable) as exc:
            failed += 1
            rows.append(
                {"id": it.id, "teacher": str(it.teacher_marks), "ai": None, "error": str(exc)}
            )
            continue
        diff = abs(g.suggested_marks - it.teacher_marks)
        errors.append(diff)
        exact += diff == 0
        near += diff <= it.step
        rows.append({"id": it.id, "teacher": str(it.teacher_marks), "ai": str(g.suggested_marks)})
    graded = len(errors)
    return Report(
        n=len(items),
        graded=graded,
        failed=failed,
        mean_abs_error=float(sum(errors, Decimal(0)) / graded) if graded else 0.0,
        exact=exact / graded if graded else 0.0,
        within_one_step=near / graded if graded else 0.0,
        rows=rows,
    )
