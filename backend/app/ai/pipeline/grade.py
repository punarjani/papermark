"""Per-question interpretation and grading (docs/01 §6 steps 4-11).

`suggest()` returns a validated suggestion or raises: `AIUnavailable` (retry later) or
`AIOutputInvalid` (stored as a failed suggestion). It never touches the database and has no
access to marks: suggestions only become marks through a teacher action.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from decimal import Decimal
from typing import Any

from app.ai.errors import AIOutputInvalid
from app.ai.pipeline.schema import GRADE_JSON_SCHEMA, GradeOut, validate_grade
from app.ai.prompts import v1
from app.ai.providers.base import TextLLMProvider, VisionLLMProvider

LOW_CONFIDENCE = 0.5
LOW_OCR_CONFIDENCE = 0.6


@dataclass(frozen=True)
class QuestionTask:
    question_id: str
    number: str
    question_text: str | None
    max_marks: Decimal
    step: Decimal
    rubric: list[dict[str, Any]]
    model_answer: str | None
    alternative_methods: list[Any]


@dataclass
class Suggestion:
    transcription: str
    grade: GradeOut
    flags: list[str] = field(default_factory=list)
    raw: dict[str, Any] = field(default_factory=dict)


async def suggest(
    task: QuestionTask,
    images: list[bytes],
    vision: VisionLLMProvider,
    text: TextLLMProvider,
    *,
    mapped: bool,
    ocr_confidence: float | None,
) -> Suggestion:
    if not images:
        raise AIOutputInvalid("no page images for this question")
    transcription = (
        await vision.transcribe(images, v1.TRANSCRIBE.format(number=task.number))
    ).strip()
    flags: set[str] = set()
    if not mapped:
        flags.add("uncertain_mapping")
    if ocr_confidence is not None and ocr_confidence < LOW_OCR_CONFIDENCE:
        flags.add("illegible")
    if not transcription or transcription.lower() in ("[no answer]", "no answer"):
        raise AIOutputInvalid("no answer found for this question")
    if "[illegible]" in transcription.lower():
        flags.add("illegible")
    parsed, raw = await text.complete_json(
        v1.GRADE_SYSTEM,
        v1.grade_user(
            number=task.number,
            question_text=task.question_text,
            max_marks=task.max_marks,
            step=task.step,
            rubric=task.rubric,
            model_answer=task.model_answer,
            alternative_methods=task.alternative_methods,
            transcription=transcription,
        ),
        GRADE_JSON_SCHEMA,
    )
    grade = validate_grade(parsed, max_marks=task.max_marks, step=task.step, rubric=task.rubric)
    flags |= set(grade.flags)
    if grade.alternative_method:
        flags.add("alternative_method")
    if grade.confidence < LOW_CONFIDENCE:
        flags.add("low_confidence")
    return Suggestion(transcription, grade, sorted(flags), {"grade": raw})
