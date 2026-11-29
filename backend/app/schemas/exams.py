"""Exam, structure and marking-scheme payloads. Marks are `Decimal` (serialised as strings)."""

from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.db.models import ChoiceRule, ExamStatus, ValuationMode
from app.schemas.common import CleanStr

Marks = Annotated[Decimal, Field(gt=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2)]


def _required_text(value: str) -> str:
    value = " ".join(value.split())
    if not value:
        raise ValueError("must not be empty")
    return value


Text = Annotated[str, AfterValidator(_required_text)]


class ExamBase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: Text = Field(max_length=200)
    course_name: Text = Field(max_length=200)
    semester: CleanStr = Field(default=None, max_length=30)
    class_name: CleanStr = Field(default=None, max_length=100)
    exam_date: date | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    pass_marks: Decimal | None = Field(
        default=None, ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2
    )
    instructions: str | None = Field(default=None, max_length=10000)
    ai_enabled: bool = False
    teacher_can_trigger_ai: bool = False


class ExamCreate(ExamBase):
    code: Text = Field(max_length=50)
    course_code: Text = Field(max_length=30)
    academic_year: str = Field(pattern=r"^\d{4}-\d{2}$", examples=["2026-27"])
    total_max_marks: Marks
    marks_step: Decimal = Field(
        default=Decimal("0.5"), gt=0, le=Decimal(10), max_digits=4, decimal_places=2
    )
    # Second valuation / moderation screens are V2; V1 creates single-valuation exams.
    valuation_mode: Literal[ValuationMode.single] = ValuationMode.single

    @field_validator("academic_year")
    @classmethod
    def consecutive_years(cls, value: str) -> str:
        start, end = value.split("-")
        if (int(start) + 1) % 100 != int(end):
            raise ValueError("use consecutive years, e.g. 2026-27")
        return value


class ExamUpdate(BaseModel):
    """Every field optional. Fields marked structural can change only while in draft."""

    model_config = ConfigDict(extra="forbid")

    # Editable until the exam is completed:
    title: Text | None = Field(default=None, max_length=200)
    course_name: Text | None = Field(default=None, max_length=200)
    semester: CleanStr = Field(default=None, max_length=30)
    class_name: CleanStr = Field(default=None, max_length=100)
    exam_date: date | None = None
    duration_minutes: int | None = Field(default=None, ge=1, le=1440)
    pass_marks: Decimal | None = Field(
        default=None, ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2
    )
    instructions: str | None = Field(default=None, max_length=10000)
    ai_enabled: bool | None = None
    teacher_can_trigger_ai: bool | None = None
    # Structural (draft only):
    code: Text | None = Field(default=None, max_length=50)
    course_code: Text | None = Field(default=None, max_length=30)
    academic_year: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}$")
    total_max_marks: Marks | None = None
    marks_step: Decimal | None = Field(
        default=None, gt=0, le=Decimal(10), max_digits=4, decimal_places=2
    )


STRUCTURAL_FIELDS = frozenset(
    {"code", "course_code", "academic_year", "total_max_marks", "marks_step"}
)


class ExamOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    code: str
    title: str
    course_code: str
    course_name: str
    academic_year: str
    semester: str | None
    class_name: str | None
    exam_date: date | None
    duration_minutes: int | None
    total_max_marks: Decimal
    pass_marks: Decimal | None
    marks_step: Decimal
    valuation_mode: ValuationMode
    ai_enabled: bool
    teacher_can_trigger_ai: bool
    status: ExamStatus
    instructions: str | None
    created_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime


# ------------------------------------------------------------------------------ structure


class QuestionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    number: str = Field(min_length=1, max_length=20)
    question_text: str | None = Field(default=None, max_length=5000)
    max_marks: Marks
    is_optional: bool = False
    children: list[QuestionIn] = Field(default_factory=list, max_length=50)


class SectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: uuid.UUID | None = None
    label: str = Field(min_length=1, max_length=20)
    title: str | None = Field(default=None, max_length=200)
    required_answers: int | None = Field(default=None, ge=1, le=500)
    choice_rule: ChoiceRule = ChoiceRule.best_n
    max_marks: Marks
    questions: list[QuestionIn] = Field(default_factory=list, max_length=200)


class StructureIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    sections: list[SectionIn] = Field(max_length=50)


class QuestionOut(BaseModel):
    id: uuid.UUID
    number: str
    question_text: str | None
    max_marks: Decimal
    is_optional: bool
    display_order: int
    has_active_scheme: bool
    children: list[QuestionOut]


class SectionOut(BaseModel):
    id: uuid.UUID
    label: str
    title: str | None
    required_answers: int | None
    choice_rule: ChoiceRule
    max_marks: Decimal
    display_order: int
    questions: list[QuestionOut]


class ProblemOut(BaseModel):
    path: str
    message: str


class StructureOut(BaseModel):
    exam_id: uuid.UUID
    status: ExamStatus
    editable: bool
    total_max_marks: Decimal
    sections_total: Decimal
    sections: list[SectionOut]
    # Completeness checks that must be empty before the exam can be published.
    problems: list[ProblemOut]
    ready_to_publish: bool


# ------------------------------------------------------------------------ marking schemes


class RubricItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(min_length=1, max_length=20, pattern=r"^[A-Za-z0-9_.-]+$")
    description: Text = Field(max_length=1000)
    marks: Marks
    keywords: list[Annotated[str, Field(min_length=1, max_length=100)]] = Field(
        default_factory=list, max_length=20
    )


class AlternativeMethod(BaseModel):
    model_config = ConfigDict(extra="forbid")

    description: Text = Field(max_length=2000)


class SchemeCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    model_answer: str | None = Field(default=None, max_length=20000)
    rubric: list[RubricItem] = Field(default_factory=list, max_length=50)
    alternative_methods: list[AlternativeMethod] = Field(default_factory=list, max_length=10)
    evaluator_notes: str | None = Field(default=None, max_length=5000)
    # Path returned by POST /exams/{id}/scheme-documents/upload-url (optional reference PDF).
    document_path: str | None = Field(default=None, max_length=200)

    @field_validator("rubric")
    @classmethod
    def unique_ids(cls, items: list[RubricItem]) -> list[RubricItem]:
        ids = [i.id.lower() for i in items]
        if len(ids) != len(set(ids)):
            raise ValueError("rubric item ids must be unique")
        return items


class SchemeOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    exam_question_id: uuid.UUID
    version: int
    model_answer: str | None
    rubric: list[RubricItem]
    alternative_methods: list[AlternativeMethod]
    evaluator_notes: str | None
    document_path: str | None
    is_active: bool
    created_by: uuid.UUID | None
    created_at: datetime


class ActiveSchemeOut(BaseModel):
    exam_question_id: uuid.UUID
    number: str
    max_marks: Decimal
    scheme: SchemeOut | None


class SchemeDocumentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    file_name: str = Field(min_length=1, max_length=255, pattern=r"(?i)\.pdf$")
    size_bytes: int = Field(gt=0)


class SchemeDocumentSlot(BaseModel):
    document_path: str
    upload_url: str
    expires_at: datetime
