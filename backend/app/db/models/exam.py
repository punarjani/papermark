from __future__ import annotations

import enum
import uuid
from datetime import date, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import Boolean, Date, DateTime, Integer, Numeric, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, pg_enum


class ExamStatus(enum.StrEnum):
    draft = "draft"
    published = "published"
    evaluating = "evaluating"
    under_review = "under_review"
    completed = "completed"
    archived = "archived"


class ValuationMode(enum.StrEnum):
    single = "single"
    double = "double"


class ChoiceRule(enum.StrEnum):
    best_n = "best_n"
    first_n = "first_n"


class Exam(Base):
    __tablename__ = "exams"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    code: Mapped[str] = mapped_column(Text)
    title: Mapped[str] = mapped_column(Text)
    course_code: Mapped[str] = mapped_column(Text)
    course_name: Mapped[str] = mapped_column(Text)
    academic_year: Mapped[str] = mapped_column(Text)
    semester: Mapped[str | None] = mapped_column(Text)
    class_name: Mapped[str | None] = mapped_column(Text)
    exam_date: Mapped[date | None] = mapped_column(Date)
    duration_minutes: Mapped[int | None] = mapped_column(Integer)
    total_max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    pass_marks: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    marks_step: Mapped[Decimal] = mapped_column(Numeric(4, 2))
    valuation_mode: Mapped[ValuationMode] = mapped_column(pg_enum(ValuationMode, "valuation_mode"))
    discrepancy_threshold: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    discrepancy_threshold_pct: Mapped[Decimal | None] = mapped_column(Numeric(5, 2))
    moderator_sees_prior_valuations: Mapped[bool] = mapped_column(Boolean)
    ai_enabled: Mapped[bool] = mapped_column(Boolean)
    teacher_can_trigger_ai: Mapped[bool] = mapped_column(Boolean)
    status: Mapped[ExamStatus] = mapped_column(pg_enum(ExamStatus, "exam_status"))
    instructions: Mapped[str | None] = mapped_column(Text)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class ExamSection(Base):
    __tablename__ = "exam_sections"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    exam_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    label: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    display_order: Mapped[int] = mapped_column(Integer)
    required_answers: Mapped[int | None] = mapped_column(Integer)
    choice_rule: Mapped[ChoiceRule] = mapped_column(pg_enum(ChoiceRule, "choice_rule"))
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))


class ExamQuestion(Base):
    __tablename__ = "exam_questions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    exam_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    section_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    parent_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    number: Mapped[str] = mapped_column(Text)
    display_order: Mapped[int] = mapped_column(Integer)
    question_text: Mapped[str | None] = mapped_column(Text)
    max_marks: Mapped[Decimal] = mapped_column(Numeric(6, 2))
    is_optional: Mapped[bool] = mapped_column(Boolean)


class MarkingScheme(Base):
    __tablename__ = "marking_schemes"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    exam_question_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    version: Mapped[int] = mapped_column(Integer)
    model_answer: Mapped[str | None] = mapped_column(Text)
    rubric: Mapped[list[dict[str, Any]]] = mapped_column(JSONB)
    alternative_methods: Mapped[list[Any]] = mapped_column(JSONB)
    evaluator_notes: Mapped[str | None] = mapped_column(Text)
    document_path: Mapped[str | None] = mapped_column(Text)
    is_active: Mapped[bool] = mapped_column(Boolean)
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
