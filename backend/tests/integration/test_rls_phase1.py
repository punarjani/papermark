"""Row Level Security for profiles, audit_logs and app_settings (docs/02 §5, docs/06 §3).

Each test runs SQL directly as the Postgres role `authenticated` (or `anon`) with JWT claims,
which is exactly what the Supabase Data API or a bug in a backend service would do. The
database must refuse cross-user access and privilege escalation on its own.
"""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncConnection, AsyncEngine

from tests.conftest import requires_db
from tests.support.db import SeededUser, seed_user

pytestmark = [pytest.mark.db, requires_db]


@asynccontextmanager
async def as_role(
    engine: AsyncEngine, role: str, user: SeededUser | None = None
) -> AsyncIterator[AsyncConnection]:
    """A transaction acting as `role` with `user`'s claims; always rolled back."""
    async with engine.connect() as conn:
        tx = await conn.begin()
        try:
            if user is not None:
                claims = json.dumps({"sub": str(user.id), "role": role})
                await conn.execute(
                    text("select set_config('request.jwt.claims', :c, true)"), {"c": claims}
                )
            await conn.execute(text(f"set local role {role}"))
            yield conn
        finally:
            if tx.is_active:
                await tx.rollback()


async def test_teacher_sees_only_own_profile(db_engine: AsyncEngine) -> None:
    me = await seed_user(db_engine, "teacher")
    other = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", me) as conn:
        ids = (await conn.execute(text("select id from public.profiles"))).scalars().all()
        assert ids == [me.id]
        hidden = await conn.execute(
            text("select count(*) from public.profiles where id = :id"), {"id": other.id}
        )
        assert hidden.scalar() == 0


async def test_admin_sees_all_profiles(db_engine: AsyncEngine) -> None:
    admin = await seed_user(db_engine, "admin")
    other = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", admin) as conn:
        found = await conn.execute(
            text("select count(*) from public.profiles where id in (:a, :b)"),
            {"a": admin.id, "b": other.id},
        )
        assert found.scalar() == 2


@pytest.mark.parametrize(
    "assignment",
    [
        "role = 'admin'",
        "is_active = false",
        "department = 'X'",
        "employee_code = 'X1'",
    ],
)
async def test_teacher_cannot_escalate_own_profile(db_engine: AsyncEngine, assignment: str) -> None:
    me = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", me) as conn:
        with pytest.raises(DBAPIError, match="only an administrator"):
            await conn.execute(
                text(f"update public.profiles set {assignment} where id = :id"),  # noqa: S608
                {"id": me.id},
            )


@pytest.mark.parametrize("column", ["email", "last_login_at", "id"])
async def test_teacher_has_no_update_grant_on_identity_columns(
    db_engine: AsyncEngine, column: str
) -> None:
    me = await seed_user(db_engine, "teacher")
    value = {"email": "'x@example.test'", "last_login_at": "now()", "id": "gen_random_uuid()"}
    async with as_role(db_engine, "authenticated", me) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text(f"update public.profiles set {column} = {value[column]} where id = :id"),  # noqa: S608
                {"id": me.id},
            )


async def test_teacher_can_rename_self_but_not_others(db_engine: AsyncEngine) -> None:
    me = await seed_user(db_engine, "teacher")
    other = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", me) as conn:
        own = await conn.execute(
            text("update public.profiles set full_name = 'New Name' where id = :id"), {"id": me.id}
        )
        assert own.rowcount == 1
        foreign = await conn.execute(
            text("update public.profiles set full_name = 'Hacked' where id = :id"),
            {"id": other.id},
        )
        assert foreign.rowcount == 0


async def test_teacher_cannot_create_profiles(db_engine: AsyncEngine) -> None:
    me = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", me) as conn:
        with pytest.raises(DBAPIError, match="row-level security"):
            await conn.execute(
                text(
                    "insert into public.profiles (id, email, full_name, role) "
                    "values (:id, 'x@example.test', 'X', 'admin')"
                ),
                {"id": uuid.uuid4()},
            )


async def test_inactive_admin_loses_admin_rights_in_database(db_engine: AsyncEngine) -> None:
    admin = await seed_user(db_engine, "admin", active=False)
    other = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", admin) as conn:
        assert (await conn.execute(text("select app.is_admin()"))).scalar() is False
        visible = await conn.execute(
            text("select count(*) from public.profiles where id = :id"), {"id": other.id}
        )
        assert visible.scalar() == 0


async def test_anon_has_no_access(db_engine: AsyncEngine) -> None:
    for table in ("profiles", "audit_logs", "app_settings"):
        async with as_role(db_engine, "anon") as conn:
            with pytest.raises(DBAPIError, match="permission denied"):
                await conn.execute(text(f"select * from public.{table}"))  # noqa: S608


# --------------------------------------------------------------------------------- audit


async def test_audit_log_visibility(db_engine: AsyncEngine) -> None:
    teacher = await seed_user(db_engine, "teacher")
    admin = await seed_user(db_engine, "admin")
    async with as_role(db_engine, "authenticated", teacher) as conn:
        audit_id = (
            await conn.execute(text("select app.write_audit('test.event', 'probe')"))
        ).scalar()
        assert (await conn.execute(text("select count(*) from public.audit_logs"))).scalar() == 0
    async with as_role(db_engine, "authenticated", admin) as conn:
        await conn.execute(text("select app.write_audit('test.event', 'probe')"))
        count = (await conn.execute(text("select count(*) from public.audit_logs"))).scalar()
        assert count is not None and count >= 1
    assert audit_id is not None


async def test_audit_actor_cannot_be_spoofed(db_engine: AsyncEngine) -> None:
    teacher = await seed_user(db_engine, "teacher")
    admin = await seed_user(db_engine, "admin")
    entity = uuid.uuid4()
    async with as_role(db_engine, "authenticated", teacher) as conn:
        await conn.execute(
            text("select app.write_audit('spoof.attempt', 'probe', :e, p_actor => :admin)"),
            {"e": entity, "admin": admin.id},
        )
        await conn.commit()
    async with db_engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "select actor_id, actor_role::text from public.audit_logs where entity_id = :e"
                ),
                {"e": entity},
            )
        ).one()
    assert row[0] == teacher.id
    assert row[1] == "teacher"


async def test_audit_is_append_only(db_engine: AsyncEngine) -> None:
    admin = await seed_user(db_engine, "admin")
    async with as_role(db_engine, "authenticated", admin) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(
                text("insert into public.audit_logs (action, entity_type) values ('x', 'y')")
            )
    async with as_role(db_engine, "authenticated", admin) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("update public.audit_logs set action = 'tampered'"))
    async with as_role(db_engine, "authenticated", admin) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("delete from public.audit_logs"))
    async with as_role(db_engine, "authenticated", admin) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("truncate public.audit_logs"))
    # Even the table owner is stopped by the append-only triggers.
    async with db_engine.connect() as conn:
        tx = await conn.begin()
        await conn.execute(text("select app.write_audit('x', 'y', p_actor => :a)"), {"a": admin.id})
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("update public.audit_logs set action = 'tampered'"))
        await tx.rollback()
    async with db_engine.connect() as conn:
        with pytest.raises(DBAPIError, match="append-only"):
            await conn.execute(text("truncate public.audit_logs"))


async def test_anonymous_cannot_write_audit(db_engine: AsyncEngine) -> None:
    async with as_role(db_engine, "anon") as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("select app.write_audit('x', 'y')"))


async def test_authenticated_without_identity_cannot_write_audit(db_engine: AsyncEngine) -> None:
    async with as_role(db_engine, "authenticated") as conn:
        with pytest.raises(DBAPIError, match="requires an authenticated user"):
            await conn.execute(text("select app.write_audit('x', 'y')"))


# ---------------------------------------------------------------------------- app_settings


async def test_settings_admin_only(db_engine: AsyncEngine) -> None:
    teacher = await seed_user(db_engine, "teacher")
    admin = await seed_user(db_engine, "admin")
    key = f"test.k{uuid.uuid4().hex[:8]}"
    async with as_role(db_engine, "authenticated", admin) as conn:
        await conn.execute(
            text("insert into public.app_settings (key, value) values (:k, '1'::jsonb)"),
            {"k": key},
        )
        await conn.commit()
    async with as_role(db_engine, "authenticated", teacher) as conn:
        seen = await conn.execute(
            text("select count(*) from public.app_settings where key = :k"), {"k": key}
        )
        assert seen.scalar() == 0
        with pytest.raises(DBAPIError, match="row-level security"):
            await conn.execute(
                text("insert into public.app_settings (key, value) values ('x.y', '1')")
            )


async def test_settings_key_format(db_engine: AsyncEngine) -> None:
    admin = await seed_user(db_engine, "admin")
    async with as_role(db_engine, "authenticated", admin) as conn:
        with pytest.raises(DBAPIError, match="check constraint"):
            await conn.execute(
                text("insert into public.app_settings (key, value) values ('Bad Key', '1')")
            )


async def test_app_schema_internals_hidden(db_engine: AsyncEngine) -> None:
    teacher = await seed_user(db_engine, "teacher")
    async with as_role(db_engine, "authenticated", teacher) as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("select * from app.alembic_version"))
    async with as_role(db_engine, "anon") as conn:
        with pytest.raises(DBAPIError, match="permission denied"):
            await conn.execute(text("select app.is_admin()"))
