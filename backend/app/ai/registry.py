"""Select providers from settings (docs/01 §6). `AI_PROVIDER=none` (default) disables AI
features; nothing else in the application changes."""

from __future__ import annotations

from app.ai.providers.base import AIProviders, OCRProvider
from app.ai.providers.openai_compat import Ollama, OpenAICompatible
from app.ai.providers.paddle_ocr import PaddleOCRProvider, paddle_available
from app.config import Settings


def _ocr(settings: Settings) -> OCRProvider | None:
    if settings.ai_ocr == "paddle" and paddle_available():
        return PaddleOCRProvider()  # pragma: no cover - optional dependency group
    return None


def build_providers(settings: Settings) -> AIProviders:
    name = settings.ai_provider
    if name == "ollama":
        o = Ollama(
            settings.ollama_base_url,
            settings.ai_vision_model,
            settings.ai_text_model,
            settings.ai_timeout_seconds,
        )
        return AIProviders("ollama", _ocr(settings), o, o)
    if name in ("institution", "hosted"):
        base = (
            settings.institution_ai_base_url
            if name == "institution"
            else settings.hosted_ai_base_url
        )
        key = (
            settings.institution_ai_api_key if name == "institution" else settings.hosted_ai_api_key
        )
        if not base:
            return AIProviders(name, None, None, None)
        c = OpenAICompatible(
            name,
            base,
            key.get_secret_value() if key else None,
            settings.ai_vision_model,
            settings.ai_text_model,
            settings.ai_timeout_seconds,
        )
        return AIProviders(name, _ocr(settings), c, c)
    return AIProviders("none", None, None, None)
