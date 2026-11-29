from __future__ import annotations

import os
import uuid
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine

from app.config import Settings
from app.main import create_app
from tests.support.apply_stubs import apply as apply_stubs
from tests.support.auth import ISSUER, FakeAuthAdmin, SigningKeys, new_signing_keys
from tests.support.db import SeededUser, create_auth_user, run_alembic, seed_user
from tests.support.storage import FakeStorage

# Tests that need PostgreSQL read this. Point it at a disposable database only —
# never at a Supabase project that holds real data. CI provides a Postgres service.
TEST_DATABASE_URL = os.environ.get("TEST_DATABASE_URL")

requires_db = pytest.mark.skipif(not TEST_DATABASE_URL, reason="TEST_DATABASE_URL not set")


def make_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "environment": "test",
        "database_url": None,
        "database_ssl": False,
        "cors_origins": ["http://localhost:5173"],
        "log_level": "WARNING",
    }
    base.update(overrides)
    return Settings(_env_file=None, **base)


ClientFactory = Callable[..., AbstractAsyncContextManager[httpx.AsyncClient]]


@pytest.fixture
def client_factory() -> ClientFactory:
    @asynccontextmanager
    async def factory(
        settings: Settings | None = None, app: FastAPI | None = None
    ) -> AsyncIterator[httpx.AsyncClient]:
        app = app or create_app(settings or make_settings())
        async with app.router.lifespan_context(app):
            transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
            async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
                yield c

    return factory


@pytest.fixture
async def client(client_factory: ClientFactory) -> AsyncIterator[httpx.AsyncClient]:
    async with client_factory() as c:
        yield c


# --------------------------------------------------------------------------- auth + database
# Shared by the Phase 1+ API and RLS tests. Database fixtures skip without TEST_DATABASE_URL.


@pytest.fixture(scope="session")
def signing_keys() -> SigningKeys:
    return new_signing_keys()


def auth_settings(**overrides: Any) -> Settings:
    base: dict[str, Any] = {
        "supabase_url": "https://test-project.supabase.co",
        "supabase_jwt_issuer": ISSUER,
        "supabase_jwks_url": "https://test-project.supabase.co/auth/v1/.well-known/jwks.json",
    }
    base.update(overrides)
    return make_settings(**base)


@pytest.fixture(scope="session")
async def db_engine() -> AsyncIterator[AsyncEngine]:
    """Superuser engine on the disposable test database, migrated to head."""
    if not TEST_DATABASE_URL:
        pytest.skip("TEST_DATABASE_URL not set")
    await apply_stubs(TEST_DATABASE_URL)
    run_alembic(TEST_DATABASE_URL, "upgrade", "head")
    settings = make_settings(database_url=TEST_DATABASE_URL)
    assert settings.database_url is not None
    engine = create_async_engine(settings.database_url.get_secret_value())
    yield engine
    await engine.dispose()


@dataclass
class ApiEnv:
    app: FastAPI
    client: httpx.AsyncClient
    keys: SigningKeys
    auth_admin: FakeAuthAdmin
    engine: AsyncEngine
    storage: FakeStorage

    def headers(self, user: SeededUser | uuid.UUID, **token_kwargs: Any) -> dict[str, str]:
        sub = user.id if isinstance(user, SeededUser) else user
        return {"Authorization": f"Bearer {self.keys.token(sub, **token_kwargs)}"}

    async def user(self, role: str = "teacher", **kwargs: Any) -> SeededUser:
        return await seed_user(self.engine, role, **kwargs)


@pytest.fixture
async def api(db_engine: AsyncEngine, signing_keys: SigningKeys) -> AsyncIterator[ApiEnv]:
    async def _create(user_id: uuid.UUID, email: str) -> None:
        await create_auth_user(db_engine, user_id, email)

    fake = FakeAuthAdmin(create_auth_user=_create)
    storage = FakeStorage()
    app = create_app(
        auth_settings(database_url=TEST_DATABASE_URL),
        jwks_fetcher=signing_keys.fetcher(),
        auth_admin=fake,
        storage=storage,
    )
    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield ApiEnv(
                app=app,
                client=c,
                keys=signing_keys,
                auth_admin=fake,
                engine=db_engine,
                storage=storage,
            )
