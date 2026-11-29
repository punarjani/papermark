"""AI data-protection policy (docs/06 §10), checked before every run.

* The provider must be on the allow-list in `app_settings` (`ai.allowed_providers`; default
  local Ollama and the institution server only).
* The hosted adapter additionally needs a recorded institutional approval
  (`ai.hosted_approval`: approver, approved_on, reference, provider and a no-training /
  no-retention confirmation). Without it the run is refused.
"""

from __future__ import annotations

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.ai.errors import AINotAllowed
from app.db.models import AppSetting

DEFAULT_ALLOWED = ["ollama", "institution"]
ALLOWED_KEY = "ai.allowed_providers"
APPROVAL_KEY = "ai.hosted_approval"
APPROVAL_FIELDS = ("approver", "approved_on", "reference", "provider")


async def _setting(session: AsyncSession, key: str) -> Any:
    row = await session.scalar(select(AppSetting).where(AppSetting.key == key))
    return None if row is None else row.value


async def allowed_providers(session: AsyncSession) -> list[str]:
    value = await _setting(session, ALLOWED_KEY)
    if isinstance(value, list) and all(isinstance(v, str) for v in value):
        return value
    return list(DEFAULT_ALLOWED)


def approval_is_valid(value: Any) -> bool:
    return (
        isinstance(value, dict)
        and all(isinstance(value.get(f), str) and value[f].strip() for f in APPROVAL_FIELDS)
        and value.get("no_training_no_retention") is True
    )


async def check_provider(session: AsyncSession, provider: str) -> None:
    if provider == "none":
        raise AINotAllowed("AI is not configured on this server (AI_PROVIDER=none)")
    if provider not in await allowed_providers(session):
        raise AINotAllowed(f"AI provider '{provider}' is not on the institution's allow-list")
    if provider == "hosted" and not approval_is_valid(await _setting(session, APPROVAL_KEY)):
        raise AINotAllowed(
            "External AI processing of student scripts needs a recorded institutional approval"
        )
