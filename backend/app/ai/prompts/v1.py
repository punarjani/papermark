"""Versioned prompts (prompt_version is stored on every suggestion).

Only the question text, rubric, model answer, alternative methods and the student's answer
(images or transcription) are sent. Never names, register numbers or other identifiers.
"""

from __future__ import annotations

import json
from decimal import Decimal
from typing import Any

PROMPT_VERSION = "grade-v1"

TRANSCRIBE = (
    "You read handwritten exam answers. Transcribe the answer to question {number} exactly as "
    "written, keeping line breaks, equations and units. Do not correct mistakes and do not "
    "solve the question. If a part is unreadable write [illegible]. If the images contain no "
    "answer to this question, reply with [no answer]."
)

GRADE_SYSTEM = (
    "You assist a teacher who evaluates exam answers. You SUGGEST marks; the teacher decides. "
    "Compare the student's answer with the marking scheme, step by step. Award marks per "
    "rubric item, never more than the item allows, and a total that is a multiple of the "
    "marking step and at most the question maximum. Accept correct alternative methods and "
    "say so. Be conservative when unsure and lower your confidence. Reply with JSON only, in "
    "exactly the requested shape. Flags: illegible, uncertain_mapping, alternative_method, "
    "low_confidence, off_topic."
)


def grade_user(
    *,
    number: str,
    question_text: str | None,
    max_marks: Decimal,
    step: Decimal,
    rubric: list[dict[str, Any]],
    model_answer: str | None,
    alternative_methods: list[Any],
    transcription: str,
) -> str:
    scheme = {
        "question": number,
        "question_text": question_text or "",
        "max_marks": str(max_marks),
        "marking_step": str(step),
        "rubric": [
            {"id": r["id"], "description": r.get("description", ""), "marks": str(r["marks"])}
            for r in rubric
        ],
        "model_answer": model_answer or "",
        "alternative_methods": alternative_methods,
    }
    return (
        "Marking scheme (JSON):\n"
        + json.dumps(scheme, ensure_ascii=False)
        + "\n\nStudent answer (transcribed):\n<<<\n"
        + transcription[:12000]
        + "\n>>>\n\nReply with JSON: {suggested_marks, confidence (0-1), explanation, "
        "step_analysis: [{rubric_id, awarded, reason}], alternative_method, flags}."
    )
