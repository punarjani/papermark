from __future__ import annotations

import enum
import uuid
from datetime import datetime

from sqlalchemy import DateTime, SmallInteger, Text, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.db.base import Base, pg_enum


class BundleStatus(enum.StrEnum):
    open = "open"
    assigned = "assigned"
    in_progress = "in_progress"
    completed = "completed"


class AssignmentStatus(enum.StrEnum):
    assigned = "assigned"
    in_progress = "in_progress"
    submitted = "submitted"
    revoked = "revoked"


class ValuationType(enum.StrEnum):
    first = "first"
    second = "second"
    moderation = "moderation"


class Bundle(Base):
    __tablename__ = "bundles"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    exam_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    name: Mapped[str] = mapped_column(Text)
    teacher_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    status: Mapped[BundleStatus] = mapped_column(pg_enum(BundleStatus, "bundle_status"))
    due_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    updated_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class BundleSubmission(Base):
    __tablename__ = "bundle_submissions"

    bundle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True)
    valuation_type: Mapped[ValuationType] = mapped_column(pg_enum(ValuationType, "valuation_type"))
    added_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))


class PaperAssignment(Base):
    __tablename__ = "paper_assignments"

    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )
    submission_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    bundle_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    teacher_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True))
    valuation_type: Mapped[ValuationType] = mapped_column(pg_enum(ValuationType, "valuation_type"))
    valuation_round: Mapped[int] = mapped_column(SmallInteger)
    status: Mapped[AssignmentStatus] = mapped_column(pg_enum(AssignmentStatus, "assignment_status"))
    assigned_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True))
    assigned_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    revoke_reason: Mapped[str | None] = mapped_column(Text)
