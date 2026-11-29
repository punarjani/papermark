"""Circuit breaker for the AI server: after repeated failures, stop calling it for a while so
jobs back off quickly and the UI can report "AI suggestions unavailable"."""

from __future__ import annotations

import time
from dataclasses import dataclass

from app.ai.errors import AIUnavailable


@dataclass
class Circuit:
    threshold: int = 3
    cooldown_s: float = 300.0
    failures: int = 0
    open_until: float = 0.0

    def check(self) -> None:
        if time.monotonic() < self.open_until:
            raise AIUnavailable("AI server marked unavailable after repeated failures")

    def success(self) -> None:
        self.failures = 0
        self.open_until = 0.0

    def failure(self) -> None:
        self.failures += 1
        if self.failures >= self.threshold:
            self.open_until = time.monotonic() + self.cooldown_s

    @property
    def is_open(self) -> bool:
        return time.monotonic() < self.open_until


CIRCUIT = Circuit()
