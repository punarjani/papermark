from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import AnnotationType, MarkSource, SessionStatus
from app.schemas.exams import StructureOut
from app.schemas.submissions import PageOut


class SessionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    assignment_id: uuid.UUID
    submission_id: uuid.UUID
    teacher_id: uuid.UUID
    status: SessionStatus
    version: int
    last_page: int
    computed_total: Decimal | None
    started_at: datetime
    last_saved_at: datetime | None
    submitted_at: datetime | None
    reopened_at: datetime | None = None
    reopen_reason: str | None = None


class AnnotationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    page_number: int
    type: AnnotationType
    data: dict[str, Any]
    z_index: int
    updated_at: datetime


class MarkIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    exam_question_id: uuid.UUID
    awarded_marks: Decimal | None = Field(
        default=None, ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2
    )
    not_attempted: bool = False
    comment: str | None = Field(default=None, max_length=2000)

    @model_validator(mode="after")
    def consistent(self) -> MarkIn:
        if self.not_attempted and self.awarded_marks is not None:
            raise ValueError("a question cannot be both marked and not attempted")
        return self


class MarksBatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID
    marks: list[MarkIn] = Field(max_length=500)


class MarkOut(BaseModel):
    exam_question_id: uuid.UUID
    awarded_marks: Decimal | None
    not_attempted: bool
    comment: str | None
    source: MarkSource
    updated_at: datetime | None


class SectionTotalOut(BaseModel):
    section_id: uuid.UUID
    label: str
    total: Decimal
    max: Decimal
    counted_question_ids: list[uuid.UUID]


class TotalsOut(BaseModel):
    sections: list[SectionTotalOut]
    overall: Decimal
    max: Decimal


class MarksOut(BaseModel):
    session_id: uuid.UUID
    version: int
    marks: list[MarkOut]
    totals: TotalsOut
    unmarked_question_ids: list[uuid.UUID]


class BatchResult(BaseModel):
    version: int
    applied: int


class SessionBundle(BaseModel):
    """Everything the workspace needs to open a script (docs/03 §7)."""

    session: SessionOut
    file_url: str
    file_url_expires_in: int
    register_number: str
    exam_id: uuid.UUID
    exam_title: str
    marks_step: Decimal
    pages: list[PageOut]
    structure: StructureOut
    marks: MarksOut
    annotations: list[AnnotationOut]
    read_only: bool
    # AI suggestions are shown when the exam enables them and the server has a provider.
    ai_enabled: bool = False
    ai_can_request: bool = False


class SessionPatch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    last_page: int = Field(ge=1, le=2000)


class HistoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    exam_question_id: uuid.UUID
    old_awarded: Decimal | None
    new_awarded: Decimal | None
    old_not_attempted: bool | None
    new_not_attempted: bool | None
    source: MarkSource
    reason: str | None
    changed_by: uuid.UUID
    changed_at: datetime
