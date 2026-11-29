"""Strict validation of model output (docs/01 §6). Invalid output is a failed suggestion.

The model is asked for exactly this JSON. Values outside the question's range, marks that are
not a multiple of the marking step, unknown rubric items or step awards above an item's marks
are rejected, not corrected.
"""

from __future__ import annotations

from decimal import Decimal, InvalidOperation
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ai.errors import AIOutputInvalid

Flag = Literal[
    "illegible", "uncertain_mapping", "alternative_method", "low_confidence", "off_topic"
]
ALLOWED_FLAGS: tuple[str, ...] = (
    "illegible",
    "uncertain_mapping",
    "alternative_method",
    "low_confidence",
    "off_topic",
)


class StepOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    rubric_id: str = Field(min_length=1, max_length=20)
    awarded: Decimal = Field(ge=0, le=Decimal("9999.99"))
    reason: str = Field(max_length=1000)


class GradeOut(BaseModel):
    model_config = ConfigDict(extra="forbid")

    suggested_marks: Decimal = Field(ge=0, le=Decimal("9999.99"))
    confidence: float = Field(ge=0.0, le=1.0, allow_inf_nan=False)
    explanation: str = Field(min_length=1, max_length=4000)
    step_analysis: list[StepOut] = Field(default_factory=list, max_length=50)
    alternative_method: bool = False
    flags: list[Flag] = Field(default_factory=list, max_length=5)

    @field_validator("explanation")
    @classmethod
    def plain_text(cls, value: str) -> str:
        # Rendered as text in the UI; strip control characters defensively.
        return "".join(c for c in value if c in "\n\t" or ord(c) >= 32).strip()


# JSON schema given to providers that support constrained decoding.
GRADE_JSON_SCHEMA: dict[str, Any] = {
    "type": "object",
    "additionalProperties": False,
    "required": ["suggested_marks", "confidence", "explanation", "step_analysis", "flags"],
    "properties": {
        "suggested_marks": {"type": "number", "minimum": 0},
        "confidence": {"type": "number", "minimum": 0, "maximum": 1},
        "explanation": {"type": "string", "maxLength": 4000},
        "step_analysis": {
            "type": "array",
            "items": {
                "type": "object",
                "additionalProperties": False,
                "required": ["rubric_id", "awarded", "reason"],
                "properties": {
                    "rubric_id": {"type": "string"},
                    "awarded": {"type": "number", "minimum": 0},
                    "reason": {"type": "string", "maxLength": 1000},
                },
            },
        },
        "alternative_method": {"type": "boolean"},
        "flags": {"type": "array", "items": {"type": "string", "enum": list(ALLOWED_FLAGS)}},
    },
}


def validate_grade(
    raw: dict[str, Any], *, max_marks: Decimal, step: Decimal, rubric: list[dict[str, Any]]
) -> GradeOut:
    try:
        out = GradeOut.model_validate(raw)
    except ValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(p) for p in first["loc"])
        raise AIOutputInvalid(f"model output failed validation at {where}: {first['msg']}") from exc
    if out.suggested_marks > max_marks:
        raise AIOutputInvalid(f"suggested {out.suggested_marks} exceeds the maximum {max_marks}")
    try:
        if step > 0 and out.suggested_marks % step != 0:
            raise AIOutputInvalid(f"suggested {out.suggested_marks} is not a multiple of {step}")
    except InvalidOperation as exc:
        raise AIOutputInvalid("suggested marks are not a valid number") from exc
    items = {str(i["id"]).lower(): Decimal(str(i["marks"])) for i in rubric}
    for s in out.step_analysis:
        limit = items.get(s.rubric_id.lower())
        if limit is None:
            raise AIOutputInvalid(f"unknown rubric item {s.rubric_id!r}")
        if s.awarded > limit:
            raise AIOutputInvalid(f"rubric item {s.rubric_id} awarded {s.awarded} > {limit}")
    return out
