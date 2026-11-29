"""Durable job queue on Postgres (docs/01 §7; ADR 0007).

* `enqueue` queues a job in the caller's transaction (so it commits with the change that
  caused it) through `app.enqueue_job()`, which applies per-role rules for user transactions.
  With a `dedupe_key`, a second QUEUED job for the same purpose is not created.
* `claim` takes the next due job with `FOR UPDATE SKIP LOCKED`, so several workers never pick
  the same job, and sets a lease (`locked_until`). A job whose lease expired (crashed worker)
  is claimable again.
* `finish` records success; `fail` retries with exponential back-off until `max_attempts`,
  or fails permanently for non-retryable errors.
"""

from __future__ import annotations

import json
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

LEASE = timedelta(minutes=10)
BACKOFF_BASE_S = 30
BACKOFF_MAX_S = 3600


@dataclass(frozen=True)
class ClaimedJob:
    id: uuid.UUID
    type: str
    payload: dict[str, Any]
    attempts: int
    max_attempts: int
    created_by: uuid.UUID | None


async def enqueue(
    session: AsyncSession,
    type_: str,
    payload: dict[str, Any],
    *,
    dedupe_key: str | None = None,
    created_by: uuid.UUID | None = None,
    priority: int = 100,
    max_attempts: int = 3,
) -> uuid.UUID | None:
    """Returns the new job id, or None when a live job with the same dedupe key exists."""
    row = await session.execute(
        text(
            "select app.enqueue_job(cast(:t as text), cast(:p as jsonb), cast(:d as text), "
            "cast(:pr as smallint), cast(:m as int), cast(:c as uuid))"
        ),
        {
            "t": type_,
            "p": _json(payload),
            "d": dedupe_key,
            "c": str(created_by) if created_by else None,
            "pr": priority,
            "m": max_attempts,
        },
    )
    value = row.scalar()
    return value if value is None or isinstance(value, uuid.UUID) else uuid.UUID(str(value))


def _json(value: dict[str, Any]) -> str:
    return json.dumps(value, default=str)


async def claim(
    session: AsyncSession, worker: str, types: list[str], now: datetime | None = None
) -> ClaimedJob | None:
    # The database clock decides (run_after defaults to the database's now()). `now` is only
    # an override for tests.
    row = (
        await session.execute(
            text(
                """
                with t as (select coalesce(cast(:now as timestamptz), clock_timestamp()) as now),
                next as (
                  select id from public.jobs, t
                  where type = any(:types) and run_after <= t.now
                    and (status = 'queued' or (status = 'running' and locked_until < t.now))
                  order by priority, run_after, created_at
                  limit 1
                  for update skip locked
                )
                update public.jobs j
                  set status = 'running', attempts = j.attempts + 1, locked_by = :w,
                      locked_until = t.now + cast(:lease as interval),
                      started_at = coalesce(j.started_at, t.now)
                from next, t where j.id = next.id
                returning j.id, j.type, j.payload, j.attempts, j.max_attempts, j.created_by
                """
            ),
            {"types": types, "now": now, "w": worker[:200], "lease": LEASE},
        )
    ).first()
    if row is None:
        return None
    return ClaimedJob(
        id=row.id,
        type=row.type,
        payload=dict(row.payload or {}),
        attempts=row.attempts,
        max_attempts=row.max_attempts,
        created_by=row.created_by,
    )


async def finish(session: AsyncSession, job_id: uuid.UUID, result: dict[str, Any]) -> None:
    await session.execute(
        text(
            "update public.jobs set status = 'succeeded', finished_at = now(), "
            "locked_until = null, locked_by = null, last_error = null, "
            "result = cast(:r as jsonb) where id = :id"
        ),
        {"id": job_id, "r": _json(result)},
    )


def backoff(attempts: int) -> timedelta:
    return timedelta(seconds=min(BACKOFF_MAX_S, BACKOFF_BASE_S * 2 ** max(0, attempts - 1)))


async def fail(
    session: AsyncSession, job: ClaimedJob, error: str, *, retryable: bool = True
) -> str:
    """Returns the new status: 'queued' (will retry) or 'failed'."""
    final = not retryable or job.attempts >= job.max_attempts
    await session.execute(
        text(
            """
            update public.jobs set
              status = cast(:s as public.job_status), last_error = :e, locked_until = null,
              locked_by = null, run_after = clock_timestamp() + cast(:delay as interval),
              finished_at = case when :final then now() end
            where id = :id
            """
        ),
        {
            "id": job.id,
            "s": "failed" if final else "queued",
            "e": error[:4000],
            "delay": timedelta(0) if final else backoff(job.attempts),
            "final": final,
        },
    )
    return "failed" if final else "queued"
