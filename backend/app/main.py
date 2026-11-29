"""FastAPI application factory."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api.v1 import api_router
from app.config import Settings, get_settings
from app.core.errors import register_error_handlers
from app.core.logging import configure_logging
from app.core.middleware import RequestContextMiddleware
from app.core.ratelimit import RateLimitMiddleware
from app.core.security import JwksFetcher, TokenVerifier
from app.db.session import Database, build_engine, build_sessionmaker
from app.integrations.supabase_auth import AuthAdmin, build_auth_admin
from app.jobs.runner import JobRunner
from app.storage.client import Storage, build_storage


def _invite_redirect_url(settings: Settings) -> str | None:
    """Where invite and reset emails send users: the frontend's set-password page."""
    if settings.auth_redirect_url:
        return settings.auth_redirect_url
    if settings.cors_origins:
        return settings.cors_origins[0] + "/auth/set-password"
    return None


def create_app(
    settings: Settings | None = None,
    *,
    jwks_fetcher: JwksFetcher | None = None,
    auth_admin: AuthAdmin | None = None,
    storage: Storage | None = None,
) -> FastAPI:
    """`jwks_fetcher`, `auth_admin` and `storage` are injection points for tests."""
    settings = settings or get_settings()
    configure_logging(settings.log_level)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        engine = build_engine(settings)
        app.state.db_engine = engine
        app.state.db_sessionmaker = build_sessionmaker(engine) if engine else None
        app.state.db = Database(app.state.db_sessionmaker) if engine else None
        runner_task: asyncio.Task[None] | None = None
        runner: JobRunner | None = None
        if settings.run_jobs_in_process and app.state.db is not None:
            # Render Free: the job runner lives in the API process (docs/01 §7).
            runner = JobRunner(app.state.db, app.state.storage, settings)
            runner_task = asyncio.create_task(runner.run_forever(settings.job_poll_seconds))
        try:
            yield
        finally:
            if runner is not None and runner_task is not None:
                runner.stop()
                await asyncio.wait({runner_task}, timeout=10)
            if engine is not None:
                await engine.dispose()

    docs = settings.expose_docs or settings.environment in ("development", "test")
    app = FastAPI(
        title="PaperMark API",
        version=__version__,
        lifespan=lifespan,
        docs_url=f"{settings.api_prefix}/docs" if docs else None,
        redoc_url=None,
        openapi_url=f"{settings.api_prefix}/openapi.json" if docs else None,
    )
    app.state.settings = settings
    app.state.token_verifier = TokenVerifier(settings, jwks_fetcher)
    app.state.auth_admin = auth_admin or build_auth_admin(settings)
    app.state.storage = storage or build_storage(settings)
    app.state.invite_redirect_url = _invite_redirect_url(settings)

    # Order (inner → outer): rate limit, CORS, request context. 429s therefore carry CORS
    # headers (the browser can read them) and request IDs.
    if settings.rate_limit_per_minute > 0:
        app.add_middleware(
            RateLimitMiddleware, prefix=settings.api_prefix, general=settings.rate_limit_per_minute
        )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.cors_origins,
        allow_credentials=False,  # bearer tokens, not cookies
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "If-Match",
            "Idempotency-Key",
            "X-Request-ID",
        ],
        expose_headers=["X-Request-ID", "ETag"],
        max_age=600,
    )
    app.add_middleware(
        RequestContextMiddleware,
        enable_hsts=settings.environment in ("staging", "production"),
    )

    register_error_handlers(app)
    app.include_router(api_router, prefix=settings.api_prefix)
    return app


app = create_app()
