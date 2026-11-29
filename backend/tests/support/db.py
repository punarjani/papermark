"""Helpers for database-backed tests (disposable PostgreSQL only)."""

from __future__ import annotations

import os
import subprocess
import sys
import uuid
from dataclasses import dataclass
from pathlib import Path

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

BACKEND_DIR = Path(__file__).resolve().parents[2]


def run_alembic(database_url: str, *args: str) -> None:
    env = {**os.environ, "DATABASE_URL": database_url, "DATABASE_SSL": "false"}
    subprocess.run(  # noqa: S603 - fixed argv, no shell
        [sys.executable, "-m", "alembic", *args], cwd=BACKEND_DIR, env=env, check=True
    )


@dataclass(frozen=True)
class SeededUser:
    id: uuid.UUID
    email: str
    full_name: str
    role: str


def unique_email(prefix: str = "user") -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}@example.test"


async def create_auth_user(engine: AsyncEngine, user_id: uuid.UUID, email: str) -> None:
    async with engine.begin() as conn:
        await conn.execute(
            text("insert into auth.users (id, email) values (:id, :email)"),
            {"id": user_id, "email": email},
        )


async def seed_user(
    engine: AsyncEngine,
    role: str = "teacher",
    *,
    active: bool = True,
    with_profile: bool = True,
    full_name: str | None = None,
    employee_code: str | None = None,
) -> SeededUser:
    """Insert an auth user (and profile) directly, as a privileged test fixture would."""
    user_id = uuid.uuid4()
    email = unique_email(role)
    name = full_name or f"Synthetic {role.title()} {user_id.hex[:6]}"
    await create_auth_user(engine, user_id, email)
    if with_profile:
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    "insert into public.profiles (id, email, full_name, role, is_active, "
                    "employee_code) values (:id, :email, :name, cast(:role as public.user_role),"
                    " :active, :code)"
                ),
                {
                    "id": user_id,
                    "email": email,
                    "name": name,
                    "role": role,
                    "active": active,
                    "code": employee_code,
                },
            )
    return SeededUser(id=user_id, email=email, full_name=name, role=role)
