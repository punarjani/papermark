from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.db.models import MarkSource, ResultMethod, ResultStatus, SessionStatus
from app.schemas.ai import AIEvaluationOut
from app.schemas.submissions import PageOut
from app.schemas.workspace import AnnotationOut, HistoryOut, SessionOut, TotalsOut


class Reason(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str = Field(min_length=1, max_length=500)

    @field_validator("reason")
    @classmethod
    def not_blank(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("a reason is required")
        return value


class SubmitProblemOut(BaseModel):
    question_id: uuid.UUID
    number: str
    issue: str
    message: str


class ValidateOut(BaseModel):
    ok: bool
    problems: list[SubmitProblemOut]
    totals: TotalsOut


class SubmitOut(BaseModel):
    session: SessionOut
    result_id: uuid.UUID
    totals: TotalsOut


class ResultListItem(BaseModel):
    id: uuid.UUID
    submission_id: uuid.UUID
    register_number: str
    student_name: str | None
    teacher_id: uuid.UUID | None
    teacher_name: str | None
    session_id: uuid.UUID | None
    session_status: SessionStatus | None
    status: ResultStatus
    method: ResultMethod
    total: Decimal
    max: Decimal
    corrected: bool
    version: int
    submitted_at: datetime | None
    approved_at: datetime | None


class ResultList(BaseModel):
    items: list[ResultListItem]
    counts: dict[str, int]


class ResultMarkOut(BaseModel):
    exam_question_id: uuid.UUID
    number: str
    max_marks: Decimal
    awarded_marks: Decimal | None
    not_attempted: bool
    source: MarkSource
    correction_reason: str | None
    teacher_awarded: Decimal | None
    teacher_not_attempted: bool
    teacher_comment: str | None
    updated_at: datetime | None


class ResultDetail(BaseModel):
    id: uuid.UUID
    exam_id: uuid.UUID
    exam_title: str
    marks_step: Decimal
    submission_id: uuid.UUID
    register_number: str
    student_name: str | None
    teacher_id: uuid.UUID | None
    teacher_name: str | None
    status: ResultStatus
    method: ResultMethod
    total: Decimal
    totals: TotalsOut
    version: int
    approved_by: uuid.UUID | None
    approved_at: datetime | None
    withheld_reason: str | None
    session: SessionOut | None
    marks: list[ResultMarkOut]
    history: list[HistoryOut]
    file_url: str | None
    file_url_expires_in: int
    pages: list[PageOut]
    annotations: list[AnnotationOut]
    ai_suggestions: list[AIEvaluationOut] = []


class CorrectionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exam_question_id: uuid.UUID
    awarded_marks: Decimal | None = Field(
        default=None, ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2
    )
    not_attempted: bool = False
    correction_reason: str = Field(min_length=1, max_length=1000)

    @model_validator(mode="after")
    def consistent(self) -> CorrectionIn:
        if self.not_attempted and self.awarded_marks is not None:
            raise ValueError("a question cannot be both marked and not attempted")
        if not self.correction_reason.strip():
            raise ValueError("every correction needs a reason")
        self.correction_reason = self.correction_reason.strip()
        return self


class CorrectionsIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    marks: list[CorrectionIn] = Field(min_length=1, max_length=500)


class BulkApproveIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    confirm: Literal[True]


class BulkApproveOut(BaseModel):
    approved: int
    skipped: int
