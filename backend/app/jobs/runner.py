"""Job runner (docs/01 §7). Runs in-process on Render Free (`RUN_JOBS_IN_PROCESS=true`) or as
a separate worker (`python -m app.jobs.runner`). Jobs are idempotent; a crashed run is
retried after its lease expires."""

from __future__ import annotations

import asyncio
import logging
import os
import socket
from collections.abc import Awaitable, Callable
from typing import Any

from app.ai.errors import AIUnavailable
from app.config import Settings, get_settings
from app.db.session import Database, build_engine, build_sessionmaker
from app.jobs import ai_evaluate, evaluated_pdf, google_import, queue
from app.storage.client import Storage, build_storage

logger = logging.getLogger("papermark.jobs")

Handler = Callable[[Database, Storage, Settings, dict[str, Any]], Awaitable[dict[str, Any]]]

HANDLERS: dict[str, Handler] = {
    evaluated_pdf.JOB_TYPE: evaluated_pdf.generate,
    ai_evaluate.JOB_TYPE: ai_evaluate.run,
    google_import.JOB_TYPE: google_import.run,
}


class JobRunner:
    def __init__(
        self,
        db: Database,
        storage: Storage,
        settings: Settings,
        handlers: dict[str, Handler] | None = None,
    ) -> None:
        self.db = db
        self.storage = storage
        self.settings = settings
        self.handlers = handlers or HANDLERS
        self.worker = f"{socket.gethostname()}:{os.getpid()}"
        self._stop = asyncio.Event()

    async def run_once(self) -> bool:
        """Process at most one due job. Returns True if a job was processed."""
        async with self.db.system_tx() as session:
            job = await queue.claim(session, self.worker, list(self.handlers))
        if job is None:
            return False
        handler = self.handlers[job.type]
        try:
            payload = {**job.payload, "_job_id": str(job.id)}
            result = await handler(self.db, self.storage, self.settings, payload)
        except evaluated_pdf.PermanentJobError as exc:
            async with self.db.system_tx() as session:
                await queue.fail(session, job, str(exc), retryable=False)
            logger.warning("Job failed permanently", extra={"job": str(job.id), "type": job.type})
        except AIUnavailable as exc:
            async with self.db.system_tx() as session:
                status = await queue.fail(session, job, f"AI unavailable: {exc}")
            logger.warning("AI unavailable", extra={"job": str(job.id), "status": status})
        except Exception as exc:
            async with self.db.system_tx() as session:
                status = await queue.fail(session, job, f"{type(exc).__name__}: {exc}")
            logger.exception("Job failed", extra={"job": str(job.id), "status": status})
        else:
            async with self.db.system_tx() as session:
                await queue.finish(session, job.id, result)
        return True

    async def run_until_idle(self, limit: int = 100) -> int:
        n = 0
        while n < limit and await self.run_once():
            n += 1
        return n

    async def run_forever(self, poll_seconds: float = 5.0) -> None:
        while not self._stop.is_set():
            try:
                worked = await self.run_once()
            except Exception:
                logger.exception("Job runner iteration failed")
                worked = False
            if not worked:
                try:
                    await asyncio.wait_for(self._stop.wait(), timeout=poll_seconds)
                except TimeoutError:
                    pass

    def stop(self) -> None:
        self._stop.set()


async def _main() -> None:  # pragma: no cover - process entrypoint
    settings = get_settings()
    engine = build_engine(settings)
    if engine is None:
        raise SystemExit("DATABASE_URL is not set")
    runner = JobRunner(Database(build_sessionmaker(engine)), build_storage(settings), settings)
    try:
        await runner.run_forever()
    finally:
        await engine.dispose()


if __name__ == "__main__":  # pragma: no cover
    asyncio.run(_main())
