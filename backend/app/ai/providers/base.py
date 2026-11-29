"""Provider interfaces (docs/01 §6). The pipeline depends only on these, so the institution's
GPU server, local Ollama or an approved hosted service are interchangeable."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Protocol


@dataclass(frozen=True)
class OcrLine:
    text: str
    # Normalized to the RENDERED (displayed) image: x0, y0, x1, y1 in [0, 1].
    bbox: tuple[float, float, float, float]
    confidence: float


class OCRProvider(Protocol):
    name: str

    async def read(self, image_png: bytes) -> list[OcrLine]: ...


class VisionLLMProvider(Protocol):
    name: str
    model: str

    async def transcribe(self, images_png: list[bytes], instruction: str) -> str: ...


class TextLLMProvider(Protocol):
    name: str
    model: str

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        """Returns (parsed JSON object, raw provider response for the audit trail)."""
        ...

    async def ping(self) -> bool: ...


@dataclass(frozen=True)
class AIProviders:
    name: str  # "ollama", "institution", "hosted", "none"
    ocr: OCRProvider | None
    vision: VisionLLMProvider | None
    text: TextLLMProvider | None

    @property
    def available(self) -> bool:
        return self.vision is not None and self.text is not None
