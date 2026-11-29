"""Apply the Supabase stand-ins to a DISPOSABLE test database.

Usage (CI / local):  python -m tests.support.apply_stubs     (reads TEST_DATABASE_URL)
Refuses to run against hosts that look like Supabase.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg  # type: ignore[import-untyped]

STUBS = Path(__file__).with_name("supabase_stubs.sql")


def _plain_dsn(url: str) -> str:
    return url.replace("postgresql+asyncpg://", "postgresql://", 1)


async def apply(url: str) -> None:
    host = urlsplit(_plain_dsn(url)).hostname or ""
    if "supabase" in host:
        raise SystemExit("Refusing to apply test stubs to a Supabase host")
    conn = await asyncpg.connect(_plain_dsn(url))
    try:
        await conn.execute(STUBS.read_text(encoding="utf-8"))
    finally:
        await conn.close()


def main() -> int:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        print("TEST_DATABASE_URL is not set", file=sys.stderr)
        return 2
    asyncio.run(apply(url))
    print("Supabase test stubs applied.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
