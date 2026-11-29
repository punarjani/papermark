"""Measure agreement between AI suggestions and reference teacher marks on the synthetic
offline set (docs/05 Phase 8).

    AI_PROVIDER=ollama uv run python -m scripts.ai_agreement            # local Ollama
    AI_PROVIDER=institution uv run python -m scripts.ai_agreement       # institution server

Prints JSON metrics (mean absolute error, exact agreement, within one marking step) and exits
non-zero if no provider is configured. Uses synthetic data only.
"""

from __future__ import annotations

import asyncio
import json
import sys

from app.ai.agreement import load, measure
from app.ai.registry import build_providers
from app.config import get_settings


async def main() -> int:
    providers = build_providers(get_settings())
    if providers.text is None:
        print("No AI provider configured (set AI_PROVIDER).", file=sys.stderr)
        return 2
    report = await measure(load(), providers.text)
    print(
        json.dumps(
            {"provider": providers.name, "model": providers.text.model, **report.as_dict()},
            indent=2,
        )
    )
    for row in report.rows:
        print(json.dumps(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
