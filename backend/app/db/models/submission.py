from __future__ import annotations

import enum
import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import BigInteger, DateTime, Integer, Numeric, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, pg_enum


class SubmissionStatus(enum.StrEnum):
    uploading = "uploading"
    validating = "validating"
    ready = "ready"
    rejected = "rejected"
    assigned = "assigned"
    in_evaluation = "in_evaluation"
    evaluated = "evaluated"
    under_review = "under_review"
    approved = "approved"


class SubmissionSource(enum.StrEnum):
    manual_upload = "manual_upload"
    bulk_upload = "bulk_upload"
    google_classroom = "google_classroom"
    google_forms = "google_forms"


class Submission(Base):
    __tablename__ = "submissions"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    exam_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    register_number: Mapped[str] = mapped_column(Text)
    student_name: Mapped[str | None] = mapped_column(Text)
    status: Mapped[SubmissionStatus] = mapped_column(pg_enum(SubmissionStatus, "submission_status"))
    source: Mapped[SubmissionSource] = mapped_column(pg_enum(SubmissionSource, "submission_source"))
    external_ref: Mapped[str | None] = mapped_column(Text)
    upload_path: Mapped[str | None] = mapped_column(Text)
    original_path: Mapped[str | None] = mapped_column(Text)
    original_sha256: Mapped[str | None] = mapped_column(Text)
    file_size_bytes: Mapped[int | None] = mapped_column(BigInteger)
    page_count: Mapped[int | None] = mapped_column(Integer)
    rejection_reason: Mapped[str | None] = mapped_column(Text)
    evaluated_pdf_path: Mapped[str | None] = mapped_column(Text)
    evaluated_pdf_version: Mapped[int] = mapped_column(Integer)
    final_total: Mapped[Decimal | None] = mapped_column(Numeric(6, 2))
    uploaded_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class SubmissionPage(Base):
    __tablename__ = "submission_pages"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    page_number: Mapped[int] = mapped_column(Integer)
    width_pt: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    height_pt: Mapped[Decimal] = mapped_column(Numeric(8, 2))
    rotation: Mapped[int] = mapped_column(SmallInteger)
    ocr_text: Mapped[str | None] = mapped_column(Text)
    ocr_blocks: Mapped[Any] = mapped_column(JSONB)
    ocr_engine: Mapped[str | None] = mapped_column(Text)
