from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.db.models import SubmissionSource, SubmissionStatus
from app.schemas.common import CleanStr

REGISTER_NUMBER = r"^[A-Za-z0-9][A-Za-z0-9/_.-]{0,49}$"


class UploadRequestItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    register_number: str = Field(pattern=REGISTER_NUMBER)
    student_name: CleanStr = Field(default=None, max_length=200)
    file_name: str = Field(min_length=1, max_length=255)
    size_bytes: int = Field(gt=0)


class UploadRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    files: list[UploadRequestItem] = Field(min_length=1, max_length=100)


class UploadSlot(BaseModel):
    index: int
    register_number: str
    submission_id: uuid.UUID | None = None
    upload_url: str | None = None
    expires_at: datetime | None = None
    error: str | None = None


class UploadSlots(BaseModel):
    max_file_bytes: int
    items: list[UploadSlot]


class PageOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    page_number: int
    width_pt: Decimal
    height_pt: Decimal
    rotation: int


class SubmissionOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    exam_id: uuid.UUID
    register_number: str
    student_name: str | None
    status: SubmissionStatus
    source: SubmissionSource
    original_sha256: str | None
    file_size_bytes: int | None
    page_count: int | None
    rejection_reason: str | None
    final_total: Decimal | None
    uploaded_by: uuid.UUID | None
    created_at: datetime
    updated_at: datetime
    # Other submissions (any exam) whose original has the same SHA-256.
    duplicate_of: list[uuid.UUID] = Field(default_factory=list)


class SubmissionDetail(SubmissionOut):
    pages: list[PageOut]


class SubmissionUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    register_number: str | None = Field(default=None, pattern=REGISTER_NUMBER)
    student_name: CleanStr = Field(default=None, max_length=200)


class FileUrl(BaseModel):
    url: str
    expires_in: int


class SubmissionList(BaseModel):
    items: list[SubmissionOut]
    page: int
    page_size: int
    total: int
    # Number of submissions per status for the whole exam (not just this page).
    counts: dict[str, int]
