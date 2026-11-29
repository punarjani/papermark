"""Retention report and (gated) purge of stored PDFs for archived exams past retention.

    uv run python -m scripts.retention                      # report only (default, safe)
    uv run python -m scripts.retention --purge-files --exam <exam-id> --confirm <exam-code>

Policy (docs/06 §12): marks, results and the audit trail are the academic record and are kept;
what expires are the stored PDF files (originals and evaluated copies) of exams that are
`archived` and whose last update is older than `retention_years` (Settings, default 7).

Purging is destructive and irreversible: it needs an exam id, its exact code as confirmation,
an archived exam past retention, and it writes an audit row. Run it only with the
institution's approval, never against a database you did not intend to change.
"""

from __future__ import annotations

import argparse
import asyncio
import sys
from datetime import UTC, datetime, timedelta

from sqlalchemy import select

from app.audit import AuditContext, write_audit
from app.config import get_settings
from app.db.models import AppSetting, Exam, ExamStatus, Submission
from app.db.session import Database, build_engine, build_sessionmaker
from app.storage.client import ANSWER_SCRIPTS, EVALUATED_SCRIPTS, build_storage


async def main(argv: list[str]) -> int:
    p = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    p.add_argument("--purge-files", action="store_true")
    p.add_argument("--exam")
    p.add_argument("--confirm")
    args = p.parse_args(argv)

    settings = get_settings()
    engine = build_engine(settings)
    if engine is None:
        print("DATABASE_URL is not set", file=sys.stderr)
        return 2
    db = Database(build_sessionmaker(engine))
    try:
        async with db.system_tx() as s:
            row = await s.scalar(select(AppSetting).where(AppSetting.key == "retention_years"))
            years = int(row.value) if row and isinstance(row.value, int) else 7
            cutoff = datetime.now(UTC) - timedelta(days=365 * years)
            exams = list(
                await s.scalars(
                    select(Exam).where(Exam.status == ExamStatus.archived, Exam.updated_at < cutoff)
                )
            )
            plan = []
            for e in exams:
                subs = list(await s.scalars(select(Submission).where(Submission.exam_id == e.id)))
                files = [x.original_path for x in subs if x.original_path] + [
                    x.evaluated_pdf_path for x in subs if x.evaluated_pdf_path
                ]
                plan.append((e, subs, files))
        print(f"Retention: {years} years (archived before {cutoff:%Y-%m-%d})")
        for e, subs, files in plan:
            print(f"  {e.id}  {e.code}  scripts={len(subs)}  stored files={len(files)}")
        if not plan:
            print("  nothing past retention")
        if not args.purge_files:
            return 0

        target = next((x for x in plan if str(x[0].id) == args.exam), None)
        if target is None:
            print("--exam must be one of the exams listed above", file=sys.stderr)
            return 2
        exam, subs, _ = target
        if args.confirm != exam.code:
            print("--confirm must equal the exam code exactly", file=sys.stderr)
            return 2
        storage = build_storage(settings)
        originals = [x.original_path for x in subs if x.original_path]
        evaluated = [x.evaluated_pdf_path for x in subs if x.evaluated_pdf_path]
        for i in range(0, len(originals), 100):
            await storage.remove(ANSWER_SCRIPTS, originals[i : i + 100])
        for i in range(0, len(evaluated), 100):
            await storage.remove(EVALUATED_SCRIPTS, evaluated[i : i + 100])
        async with db.system_tx() as s:
            await write_audit(
                s,
                AuditContext(),
                action="retention.purge_files",
                entity_type="exam",
                entity_id=exam.id,
                exam_id=exam.id,
                after={"originals": len(originals), "evaluated": len(evaluated), "years": years},
            )
        print(
            f"Removed {len(originals)} originals and {len(evaluated)} evaluated PDFs of {exam.code}"
        )
        return 0
    finally:
        await engine.dispose()


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main(sys.argv[1:])))
