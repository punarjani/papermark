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


class SessionStatus(enum.StrEnum):
    in_progress = "in_progress"
    submitted = "submitted"
    reopened = "reopened"


class MarkSource(enum.StrEnum):
    manual = "manual"
    ai_accepted = "ai_accepted"
    ai_modified = "ai_modified"
    admin_correction = "admin_correction"


class AnnotationType(enum.StrEnum):
    pen = "pen"
    pencil = "pencil"
    highlighter = "highlighter"
    tick = "tick"
    cross = "cross"
    text = "text"
    mark_label = "mark_label"


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class EvaluationSession(Base):
    __tablename__ = "evaluation_sessions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    assignment_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    teacher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    status: Mapped[SessionStatus] = mapped_column(pg_enum(SessionStatus, "session_status"))
    version: Mapped[int] = mapped_column(Integer)
    last_batch_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    last_page: Mapped[int] = mapped_column(Integer)
    computed_total: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    section_totals: Mapped[Any] = mapped_column(JSONB)
    started_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    last_saved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    submitted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopened_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    reopen_reason: Mapped[str | None] = mapped_column(Text)


class QuestionMark(Base):
    __tablename__ = "question_marks"

    id: Mapped[uuid.UUID] = _uuid_pk()
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    exam_question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    awarded_marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    not_attempted: Mapped[bool] = mapped_column(Boolean)
    source: Mapped[MarkSource] = mapped_column(pg_enum(MarkSource, "mark_source"))
    ai_evaluation_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    comment: Mapped[str | None] = mapped_column(Text)
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class QuestionMarkHistory(Base):
    __tablename__ = "question_mark_history"

    id: Mapped[uuid.UUID] = _uuid_pk()
    question_mark_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    result_question_mark_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    session_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    exam_question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    old_awarded: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    new_awarded: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    old_not_attempted: Mapped[bool | None] = mapped_column(Boolean)
    new_not_attempted: Mapped[bool | None] = mapped_column(Boolean)
    source: Mapped[MarkSource] = mapped_column(pg_enum(MarkSource, "mark_source"))
    reason: Mapped[str | None] = mapped_column(Text)
    changed_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    changed_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )


class Annotation(Base):
    __tablename__ = "annotations"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    session_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    page_number: Mapped[int] = mapped_column(Integer)
    type: Mapped[AnnotationType] = mapped_column(pg_enum(AnnotationType, "annotation_type"))
    data: Mapped[dict[str, Any]] = mapped_column(JSONB)
    z_index: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=text("now()")
    )
    deleted_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
