from __future__ import annotations

import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import AIDecision, AIStatus

ProviderName = Literal["ollama", "institution", "hosted"]


class AIEvaluationOut(BaseModel):
    """A suggestion as shown to teachers and admins. Raw provider output is not exposed."""

    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    submission_id: uuid.UUID
    exam_question_id: uuid.UUID
    status: AIStatus
    provider: str
    model: str
    prompt_version: str
    transcription: str | None
    suggested_marks: Decimal | None
    max_marks: Decimal
    confidence: Decimal | None
    explanation: str | None
    step_analysis: list[dict[str, Any]] | None
    alternative_method: bool
    flags: list[str]
    regions: list[dict[str, Any]] | None
    error: str | None
    decision: AIDecision
    decided_by: uuid.UUID | None
    decided_at: datetime | None
    created_at: datetime


class TriggerIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question_ids: list[uuid.UUID] = Field(default_factory=list, max_length=200)


class TriggerOut(BaseModel):
    queued: bool
    job_id: uuid.UUID | None


class BulkTriggerOut(BaseModel):
    queued: int
    skipped: int


class AcceptIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID
    comment: str | None = Field(default=None, max_length=2000)


class ModifyIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    batch_id: uuid.UUID
    awarded_marks: Decimal = Field(ge=0, le=Decimal("9999.99"), max_digits=6, decimal_places=2)
    comment: str | None = Field(default=None, max_length=2000)


class RejectIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    reason: str | None = Field(default=None, max_length=500)


class HostedApproval(BaseModel):
    model_config = ConfigDict(extra="forbid")

    approver: str = Field(min_length=1, max_length=200)
    approved_on: date
    reference: str = Field(min_length=1, max_length=200)
    provider: str = Field(min_length=1, max_length=200)
    no_training_no_retention: Literal[True]


class AISettings(BaseModel):
    model_config = ConfigDict(extra="forbid")

    allowed_providers: list[ProviderName] = Field(max_length=3)
    hosted_approval: HostedApproval | None = None


class AIStatusOut(BaseModel):
    provider: str
    configured: bool
    allowed: bool
    reachable: bool | None
    circuit_open: bool
    queued_jobs: int
    ocr: bool
    vision_model: str | None
    text_model: str | None
    hosted_approval_recorded: bool
    settings: AISettings
