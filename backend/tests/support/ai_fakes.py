"""Deterministic AI stand-ins (tests and the offline harness). They implement the provider
interfaces, so the real pipeline, validation and job code run unchanged."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from decimal import ROUND_FLOOR, Decimal
from typing import Any

from app.ai.errors import AIUnavailable
from app.ai.providers.base import AIProviders, OcrLine


@dataclass
class FakeOCR:
    """Returns given lines per call (one list per page, in order)."""

    pages: list[list[OcrLine]] = field(default_factory=list)
    name: str = "fake-ocr"
    calls: int = 0

    async def read(self, image_png: bytes) -> list[OcrLine]:
        i = self.calls
        self.calls += 1
        return self.pages[i] if i < len(self.pages) else []


@dataclass
class FakeVision:
    """Returns a canned transcription per question number (from the instruction text)."""

    answers: dict[str, str] = field(default_factory=dict)
    default: str = "[no answer]"
    name: str = "fake"
    model: str = "fake-vision"
    vision_model: str = "fake-vision"
    seen: list[tuple[int, str]] = field(default_factory=list)
    down: bool = False

    async def transcribe(self, images_png: list[bytes], instruction: str) -> str:
        if self.down:
            raise AIUnavailable("fake AI server down")
        self.seen.append((len(images_png), instruction))
        m = re.search(r"question (\S+?) exactly", instruction)
        return self.answers.get(m.group(1) if m else "", self.default)


def keyword_grade(user_prompt: str) -> dict[str, Any]:
    """Award each rubric item whose keywords (or description words) appear in the answer."""
    scheme = json.loads(user_prompt.split("Marking scheme (JSON):\n", 1)[1].split("\n\n", 1)[0])
    answer = user_prompt.split("<<<\n", 1)[1].split("\n>>>", 1)[0].lower()
    step = Decimal(scheme["marking_step"])
    steps, total = [], Decimal(0)
    for item in scheme["rubric"]:
        words = [w for w in re.findall(r"[a-z0-9]{4,}", item["description"].lower())]
        hit = any(w in answer for w in words)
        awarded = Decimal(item["marks"]) if hit else Decimal(0)
        total += awarded
        steps.append(
            {
                "rubric_id": item["id"],
                "awarded": float(awarded),
                "reason": "keyword match" if hit else "missing",
            }
        )
    total = min(total, Decimal(scheme["max_marks"]))
    total = (total / step).to_integral_value(rounding=ROUND_FLOOR) * step
    ratio = float(total / Decimal(scheme["max_marks"])) if Decimal(scheme["max_marks"]) else 0
    return {
        "suggested_marks": float(total),
        "confidence": 0.9 if ratio in (0.0, 1.0) else 0.7,
        "explanation": f"Matched {sum(1 for s in steps if s['awarded'])} of {len(steps)} items.",
        "step_analysis": steps,
        "alternative_method": False,
        "flags": [],
    }


@dataclass
class FakeText:
    """Grades with `keyword_grade`, or returns a fixed (possibly invalid) response."""

    fixed: dict[str, Any] | None = None
    name: str = "fake"
    model: str = "fake-text"
    prompts: list[str] = field(default_factory=list)
    down: bool = False

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        if self.down:
            raise AIUnavailable("fake AI server down")
        self.prompts.append(user)
        out = self.fixed if self.fixed is not None else keyword_grade(user)
        return out, {"fake": True}

    async def ping(self) -> bool:
        return not self.down


def fake_providers(
    vision: FakeVision | None = None, text: FakeText | None = None, ocr: FakeOCR | None = None
) -> AIProviders:
    return AIProviders("ollama", ocr, vision or FakeVision(), text or FakeText())
