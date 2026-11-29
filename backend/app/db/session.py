"""Async database engine and session factory.

The engine is created lazily so the API can start (and report "not ready") when the
database is not configured or unreachable, instead of crashing on import.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)

from app.config import Settings

logger = logging.getLogger("papermark.db")


def build_engine(settings: Settings) -> AsyncEngine | None:
    if settings.database_url is None:
        return None
    connect_args: dict[str, Any] = {"timeout": 10, "command_timeout": 30}
    if settings.database_ssl:
        connect_args["ssl"] = "require"
    return create_async_engine(
        settings.database_url.get_secret_value(),
        pool_size=settings.database_pool_size,
        max_overflow=settings.database_max_overflow,
        pool_pre_ping=True,
        pool_recycle=1800,
        connect_args=connect_args,
    )


def build_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


class Database:
    """Transaction scopes (docs/01-system-architecture.md §4.2 step 4).

    * `user_tx(claims_json)` runs as Postgres role `authenticated` with the caller's JWT
      claims, so Row Level Security applies to the backend's own queries.
    * `system_tx()` uses the privileged connection, for trusted service work only
      (bootstrap, background jobs, bookkeeping such as last-login timestamps).

    Both commit when the block exits normally and roll back on any exception.
    `SET LOCAL` settings end with the transaction, so pooled connections never leak a role.
    """

    def __init__(self, sessionmaker: async_sessionmaker[AsyncSession]) -> None:
        self._sessionmaker = sessionmaker

    @asynccontextmanager
    async def user_tx(self, claims_json: str) -> AsyncIterator[AsyncSession]:
        async with self._sessionmaker() as session, session.begin():
            await session.execute(
                text("select set_config('request.jwt.claims', :claims, true)"),
                {"claims": claims_json},
            )
            await session.execute(text("set local role authenticated"))
            yield session

    @asynccontextmanager
    async def system_tx(self) -> AsyncIterator[AsyncSession]:
        async with self._sessionmaker() as session, session.begin():
            yield session


async def check_database(engine: AsyncEngine | None, timeout_s: float = 5.0) -> str:
    """Return "ok", "not_configured" or "unavailable". Never raises, never leaks details."""
    if engine is None:
        return "not_configured"
    try:
        async with asyncio.timeout(timeout_s), engine.connect() as conn:
            await conn.execute(text("select 1"))
        return "ok"
    except Exception:
        logger.warning("Database readiness check failed", exc_info=True)
        return "unavailable"
