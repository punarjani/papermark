from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.db.models import AssignmentStatus, BundleStatus, SubmissionStatus


class Progress(BaseModel):
    """Live (non-revoked) assignments by status."""

    total: int = 0
    assigned: int = 0
    in_progress: int = 0
    submitted: int = 0


class BundleOut(BaseModel):
    id: uuid.UUID
    exam_id: uuid.UUID
    name: str
    status: BundleStatus
    teacher_id: uuid.UUID | None
    teacher_name: str | None
    due_at: datetime | None
    created_at: datetime
    script_count: int
    progress: Progress


class BundleScript(BaseModel):
    submission_id: uuid.UUID
    register_number: str
    # Shown to administrators only; teachers evaluate by register number.
    student_name: str | None
    page_count: int | None
    submission_status: SubmissionStatus
    assignment_id: uuid.UUID | None
    assignment_status: AssignmentStatus | None


class BundleDetail(BundleOut):
    exam_title: str
    exam_code: str
    scripts: list[BundleScript]


class BundleCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=100)
    submission_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)
    due_at: datetime | None = None


class AutoSplit(BaseModel):
    """Either `size` (scripts per unassigned bundle) or `teacher_ids` (split evenly and assign)."""

    model_config = ConfigDict(extra="forbid")

    size: int | None = Field(default=None, ge=1, le=1000)
    teacher_ids: list[uuid.UUID] | None = Field(default=None, min_length=1, max_length=200)
    due_at: datetime | None = None

    @model_validator(mode="after")
    def exactly_one(self) -> AutoSplit:
        if (self.size is None) == (self.teacher_ids is None):
            raise ValueError("give either size or teacher_ids")
        return self


class AssignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: uuid.UUID
    due_at: datetime | None = None


class ReassignBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    teacher_id: uuid.UUID
    reason: str = Field(min_length=3, max_length=500)


class AddScripts(BaseModel):
    model_config = ConfigDict(extra="forbid")

    submission_ids: list[uuid.UUID] = Field(min_length=1, max_length=1000)


class AssignmentOut(BaseModel):
    id: uuid.UUID
    submission_id: uuid.UUID
    register_number: str
    page_count: int | None
    bundle_id: uuid.UUID
    bundle_name: str
    exam_id: uuid.UUID
    exam_title: str
    exam_code: str
    status: AssignmentStatus
    assigned_at: datetime
    due_at: datetime | None


class TeacherDashboard(BaseModel):
    assigned: int
    in_progress: int
    submitted: int
    bundles: int
    next_due_at: datetime | None
    exams: list[dict[str, str | int]]


class TeacherWorkload(BaseModel):
    teacher_id: uuid.UUID
    full_name: str
    bundles: int
    progress: Progress


class ExamProgress(BaseModel):
    exam_id: uuid.UUID
    scripts_total: int
    scripts_ready_unbundled: int
    scripts_by_status: dict[str, int]
    bundles: list[BundleOut]
    teachers: list[TeacherWorkload]


class AdminDashboard(BaseModel):
    exams_by_status: dict[str, int]
    scripts_by_status: dict[str, int]
    teachers_active: int
    teachers: list[TeacherWorkload]
    assignments: Progress
