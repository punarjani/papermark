"""Per-caller rate limits (docs/06 §7): API 120 requests/min per user, signed-URL issuance
30/min, AI requests 10/min. Sliding window in process memory.

The caller key is a hash of the bearer token (one key per session; the token itself is never
stored) or the client IP for anonymous requests. With several API instances each enforces its
own window (limits multiply by the instance count); a shared store is a production option
documented in the runbook. `/health` is not limited.
"""

from __future__ import annotations

import hashlib
import json
import re
import time
from collections import deque
from dataclasses import dataclass

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from app.core.logging import request_id_var


@dataclass(frozen=True)
class Rule:
    name: str
    limit: int
    window_s: float
    method: str | None
    pattern: re.Pattern[str]


def default_rules(prefix: str, general: int = 120) -> list[Rule]:
    p = re.escape(prefix)
    return [
        Rule(
            "ai",
            10,
            60,
            "POST",
            re.compile(
                rf"^{p}/(submissions/[^/]+/ai-evaluations|exams/[^/]+/ai-evaluations:bulk)$"
            ),
        ),
        Rule(
            "signed_url",
            30,
            60,
            None,
            re.compile(
                rf"^{p}/(submissions/[^/]+/(file-url|evaluated-pdf-url)|assignments/[^/]+/session"
                rf"|results/[^/]+|exams/[^/]+/marking-schemes/[^/]+/document-url)$"
            ),
        ),
        Rule("oauth", 10, 60, None, re.compile(rf"^{p}/integrations/google/oauth/")),
        Rule("api", general, 60, None, re.compile(rf"^{p}/")),
    ]


class RateLimitMiddleware:
    def __init__(
        self, app: ASGIApp, *, prefix: str, general: int = 120, max_keys: int = 50_000
    ) -> None:
        self.app = app
        self.rules = default_rules(prefix, general)
        self.health = f"{prefix}/health"
        self.max_keys = max_keys
        self.hits: dict[tuple[str, str], deque[float]] = {}

    @staticmethod
    def _key(scope: Scope) -> str:
        headers = dict(scope["headers"])
        auth = headers.get(b"authorization", b"")
        if auth.lower().startswith(b"bearer "):
            return "t:" + hashlib.sha256(auth[7:]).hexdigest()[:32]
        client = scope.get("client")
        return "ip:" + (client[0] if client else "unknown")

    def _check(self, key: str, rule: Rule, now: float) -> float | None:
        """None if allowed (and recorded); otherwise seconds until a slot frees."""
        bucket = self.hits.get((rule.name, key))
        if bucket is None:
            if len(self.hits) >= self.max_keys:
                self._evict(now)
            bucket = self.hits.setdefault((rule.name, key), deque())
        while bucket and now - bucket[0] >= rule.window_s:
            bucket.popleft()
        if len(bucket) >= rule.limit:
            return rule.window_s - (now - bucket[0])
        bucket.append(now)
        return None

    def _evict(self, now: float) -> None:
        stale = [k for k, b in self.hits.items() if not b or now - b[-1] > 120]
        for k in stale:
            del self.hits[k]
        if len(self.hits) >= self.max_keys:  # still full: drop the oldest half
            for k in list(self.hits)[: self.max_keys // 2]:
                del self.hits[k]

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope.get("method") == "OPTIONS":
            await self.app(scope, receive, send)
            return
        path = scope.get("path", "")
        if path == self.health or path.startswith(self.health + "/"):
            await self.app(scope, receive, send)
            return
        key = self._key(scope)
        now = time.monotonic()
        for rule in self.rules:
            if rule.method and scope.get("method") != rule.method:
                continue
            if not rule.pattern.match(path):
                continue
            wait = self._check(key, rule, now)
            if wait is not None:
                await self._reject(send, wait, rule.name)
                return
        await self.app(scope, receive, send)

    @staticmethod
    async def _reject(send: Send, wait: float, name: str) -> None:
        body = json.dumps(
            {
                "error": {
                    "code": "RATE_LIMITED",
                    "request_id": request_id_var.get(),
                    "message": "Too many requests. Please wait a moment and try again.",
                    "details": [
                        {"field": "limit", "issue": name, "message": f"retry in {int(wait) + 1}s"}
                    ],
                }
            }
        ).encode()
        start: Message = {
            "type": "http.response.start",
            "status": 429,
            "headers": [
                (b"content-type", b"application/json"),
                (b"retry-after", str(int(wait) + 1).encode()),
                (b"content-length", str(len(body)).encode()),
            ],
        }
        await send(start)
        await send({"type": "http.response.body", "body": body})
