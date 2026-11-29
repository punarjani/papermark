from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, DateTime, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, pg_enum
from app.db.models.evaluation import MarkSource


class ResultStatus(enum.StrEnum):
    pending_review = "pending_review"
    approved = "approved"
    withheld = "withheld"


class ResultMethod(enum.StrEnum):
    single_valuation = "single_valuation"
    average = "average"
    moderated = "moderated"
    admin_corrected = "admin_corrected"


class SubmissionResult(Base):
    __tablename__ = "submission_results"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[ResultStatus] = mapped_column(pg_enum(ResultStatus, "result_status"))
    method: Mapped[ResultMethod] = mapped_column(pg_enum(ResultMethod, "result_method"))
    source_session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    total: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    section_totals: Mapped[dict[str, Any]] = mapped_column(JSONB)
    version: Mapped[int] = mapped_column(Integer)
    reviewed_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approved_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    approved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    withheld_reason: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class ResultQuestionMark(Base):
    __tablename__ = "result_question_marks"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    result_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    exam_question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    awarded_marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    not_attempted: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[MarkSource] = mapped_column(pg_enum(MarkSource, "mark_source"))
    source_question_mark_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    correction_reason: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
