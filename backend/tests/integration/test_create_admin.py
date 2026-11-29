"""First-admin bootstrap script, against the disposable test database and a fake Auth API."""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine

from app.db.session import Database, build_sessionmaker
from scripts.create_admin import BootstrapError, bootstrap_admin
from tests.conftest import requires_db
from tests.support.auth import FakeAuthAdmin
from tests.support.db import create_auth_user, seed_user, unique_email

pytestmark = [pytest.mark.db, requires_db]


@pytest.fixture
def fake(db_engine: AsyncEngine) -> FakeAuthAdmin:
    async def _create(user_id: uuid.UUID, email: str) -> None:
        await create_auth_user(db_engine, user_id, email)

    return FakeAuthAdmin(create_auth_user=_create)


async def test_bootstrap_creates_admin_and_audits(
    db_engine: AsyncEngine, fake: FakeAuthAdmin
) -> None:
    db = Database(build_sessionmaker(db_engine))
    email = unique_email("boot")
    result = await bootstrap_admin(
        db,
        fake,
        email=email.upper(),
        full_name="  First   Admin ",
        redirect_to="https://papermark.example.edu/auth/set-password",
        allow_additional=True,  # the shared test DB already has admins
    )
    assert result is not None and result.email == email
    async with db_engine.connect() as conn:
        row = (
            await conn.execute(
                text("select role::text, full_name from public.profiles where id = :id"),
                {"id": uuid.UUID(result.profile_id)},
            )
        ).one()
        audit = (
            await conn.execute(
                text("select action, actor_id from public.audit_logs where entity_id = :id"),
                {"id": uuid.UUID(result.profile_id)},
            )
        ).one()
    assert row == ("admin", "First Admin")
    assert audit[0] == "admin.bootstrap" and str(audit[1]) == result.profile_id
    assert fake.calls[0][1]["redirect_to"] == "https://papermark.example.edu/auth/set-password"


async def test_bootstrap_refuses_when_admin_exists(
    db_engine: AsyncEngine, fake: FakeAuthAdmin
) -> None:
    await seed_user(db_engine, "admin")
    db = Database(build_sessionmaker(db_engine))
    with pytest.raises(BootstrapError, match="already exist"):
        await bootstrap_admin(db, fake, email=unique_email(), full_name="X", redirect_to=None)
    assert fake.calls == []


async def test_bootstrap_dry_run_changes_nothing(
    db_engine: AsyncEngine, fake: FakeAuthAdmin
) -> None:
    db = Database(build_sessionmaker(db_engine))
    result = await bootstrap_admin(
        db,
        fake,
        email=unique_email(),
        full_name="X",
        redirect_to=None,
        allow_additional=True,
        dry_run=True,
    )
    assert result is None and fake.calls == []


@pytest.mark.parametrize(("email", "name"), [("nope", "X"), ("a@example.test", " ")])
async def test_bootstrap_validates_input(
    db_engine: AsyncEngine, fake: FakeAuthAdmin, email: str, name: str
) -> None:
    db = Database(build_sessionmaker(db_engine))
    with pytest.raises(BootstrapError):
        await bootstrap_admin(
            db, fake, email=email, full_name=name, redirect_to=None, allow_additional=True
        )
