"""Append-only audit trail (docs/06-security-strategy.md §9).

Writes go through `app.write_audit()` in the SAME transaction as the change they describe,
so an audited change and its audit row commit or roll back together. For `authenticated`
transactions the database takes the actor from the JWT; it cannot be passed in.
"""

from __future__ import annotations

import ipaddress
import json
import uuid
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import request_id_var

_WRITE = text(
    """
    select app.write_audit(
      cast(:action as text), cast(:entity_type as text), cast(:entity_id as uuid),
      cast(:exam_id as uuid), cast(:before as jsonb), cast(:after as jsonb),
      cast(:ip as inet), cast(:user_agent as text), cast(:request_id as text),
      cast(:actor as uuid)
    )
    """
)


@dataclass(frozen=True)
class AuditContext:
    ip_address: str | None = None
    user_agent: str | None = None
    request_id: str | None = None

    @classmethod
    def from_request(cls, request: Request) -> AuditContext:
        host = request.client.host if request.client else None
        try:
            ip = str(ipaddress.ip_address(host)) if host else None
        except ValueError:
            ip = None
        return cls(
            ip_address=ip,
            user_agent=(request.headers.get("user-agent") or "")[:500] or None,
            request_id=request_id_var.get(),
        )


def _jsonb(value: dict[str, Any] | None) -> str | None:
    return None if value is None else json.dumps(value, default=str)


async def write_audit(
    session: AsyncSession,
    ctx: AuditContext,
    *,
    action: str,
    entity_type: str,
    entity_id: uuid.UUID | None = None,
    exam_id: uuid.UUID | None = None,
    before: dict[str, Any] | None = None,
    after: dict[str, Any] | None = None,
    actor_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """`actor_id` is honoured only in privileged (system) transactions."""
    result = await session.execute(
        _WRITE,
        {
            "action": action,
            "entity_type": entity_type,
            "entity_id": str(entity_id) if entity_id else None,
            "exam_id": str(exam_id) if exam_id else None,
            "before": _jsonb(before),
            "after": _jsonb(after),
            "ip": ctx.ip_address,
            "user_agent": ctx.user_agent,
            "request_id": ctx.request_id,
            "actor": str(actor_id) if actor_id else None,
        },
    )
    audit_id = result.scalar_one()
    return audit_id if isinstance(audit_id, uuid.UUID) else uuid.UUID(str(audit_id))
