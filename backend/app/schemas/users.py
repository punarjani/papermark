from __future__ import annotations

import uuid
from datetime import datetime
from typing import Annotated, Literal

from pydantic import AfterValidator, BaseModel, ConfigDict, Field, field_validator

from app.db.models import UserRole
from app.schemas.common import CleanStr, Email

_PHONE_ALLOWED = set("0123456789+-() ")


def _phone(value: str | None) -> str | None:
    if value is None:
        return None
    value = value.strip()
    if not value:
        return None
    if len(value) > 30 or not set(value) <= _PHONE_ALLOWED:
        raise ValueError("phone may contain digits, spaces and + - ( ) only")
    return value


Phone = Annotated[str | None, AfterValidator(_phone)]


class ProfileOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str
    full_name: str
    role: UserRole
    employee_code: str | None
    department: str | None
    phone: str | None
    is_active: bool
    last_login_at: datetime | None
    created_at: datetime


class WorkloadOut(BaseModel):
    bundles: int
    assigned: int
    in_progress: int
    submitted: int


class TeacherDetailOut(ProfileOut):
    workload: WorkloadOut


class MeOut(ProfileOut):
    permissions: list[str]


class MeUpdate(BaseModel):
    """Users may change only these fields of their own profile."""

    model_config = ConfigDict(extra="forbid")

    full_name: CleanStr = Field(default=None, max_length=200)
    phone: Phone = None


class TeacherCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    email: Email
    full_name: str = Field(min_length=1, max_length=200)
    employee_code: CleanStr = Field(default=None, max_length=50)
    department: CleanStr = Field(default=None, max_length=120)
    phone: Phone = None

    @field_validator("full_name")
    @classmethod
    def normalize_name(cls, value: str) -> str:
        value = " ".join(value.split())
        if not value:
            raise ValueError("full name is required")
        return value


class TeacherUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    full_name: CleanStr = Field(default=None, max_length=200)
    employee_code: CleanStr = Field(default=None, max_length=50)
    department: CleanStr = Field(default=None, max_length=120)
    phone: Phone = None


class TeacherActionOut(BaseModel):
    teacher: ProfileOut
    # Result of the matching Supabase Auth call (invite email, ban/unban). The database change
    # is authoritative; "failed" means the admin should retry the action.
    auth_sync: Literal["ok", "failed"]
    message: str | None = None


class ImportRowResult(BaseModel):
    row: int
    email: str | None
    status: Literal["created", "valid", "skipped", "error"]
    message: str | None = None
    teacher_id: uuid.UUID | None = None


class ImportResult(BaseModel):
    dry_run: bool
    total_rows: int
    created: int
    valid: int
    skipped: int
    errors: int
    rows: list[ImportRowResult]
