"""OpenAI-compatible chat API (vLLM, Ollama's /v1, hosted services) and Ollama's native API.

Images are sent as base64 data URIs. Responses are parsed as JSON objects; anything else is
invalid output. Network errors, timeouts, 429 and 5xx are `AIUnavailable` (retried later).
"""

from __future__ import annotations

import base64
import json
from typing import Any

import httpx

from app.ai.errors import AIOutputInvalid, AIUnavailable


def _parse_json(content: str) -> dict[str, Any]:
    text = content.strip()
    if text.startswith("```"):
        text = text.strip("`")
        text = text[text.find("{") :] if "{" in text else text
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end <= start:
        raise AIOutputInvalid("model did not return a JSON object")
    try:
        value = json.loads(text[start : end + 1])
    except json.JSONDecodeError as exc:
        raise AIOutputInvalid("model returned malformed JSON") from exc
    if not isinstance(value, dict):
        raise AIOutputInvalid("model did not return a JSON object")
    return value


class _Http:
    def __init__(
        self,
        base_url: str,
        headers: dict[str, str],
        timeout_s: float,
        transport: httpx.AsyncBaseTransport | None,
    ) -> None:
        self.base = base_url.rstrip("/")
        self.headers = headers
        self.timeout = timeout_s
        self.transport = transport

    async def post(self, path: str, body: dict[str, Any]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=self.timeout, headers=self.headers
            ) as c:
                r = await c.post(self.base + path, json=body)
        except httpx.HTTPError as exc:
            raise AIUnavailable(f"AI server unreachable: {type(exc).__name__}") from exc
        if r.status_code == 429 or r.status_code >= 500:
            raise AIUnavailable(f"AI server busy or failing (HTTP {r.status_code})")
        if r.status_code >= 300:
            raise AIOutputInvalid(f"AI server refused the request (HTTP {r.status_code})")
        try:
            data = r.json()
        except ValueError as exc:
            raise AIOutputInvalid("AI server returned a non-JSON response") from exc
        if not isinstance(data, dict):
            raise AIOutputInvalid("AI server returned an unexpected response")
        return data

    async def get_ok(self, path: str) -> bool:
        try:
            async with httpx.AsyncClient(
                transport=self.transport, timeout=min(self.timeout, 5.0), headers=self.headers
            ) as c:
                r = await c.get(self.base + path)
        except httpx.HTTPError:
            return False
        return r.status_code < 300


def _data_uri(png: bytes) -> str:
    return "data:image/png;base64," + base64.b64encode(png).decode()


class OpenAICompatible:
    """`/v1/chat/completions`; used for the institution server and (approved) hosted APIs."""

    def __init__(
        self,
        name: str,
        base_url: str,
        api_key: str | None,
        vision_model: str,
        text_model: str,
        timeout_s: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        headers = {"Authorization": f"Bearer {api_key}"} if api_key else {}
        self.name = name
        self.model = text_model
        self.vision_model = vision_model
        self._http = _Http(base_url, headers, timeout_s, transport)

    async def _chat(
        self, model: str, messages: list[dict[str, Any]], **extra: Any
    ) -> dict[str, Any]:
        return await self._http.post(
            "/v1/chat/completions",
            {"model": model, "messages": messages, "temperature": 0, **extra},
        )

    @staticmethod
    def _content(resp: dict[str, Any]) -> str:
        try:
            return str(resp["choices"][0]["message"]["content"] or "")
        except (KeyError, IndexError, TypeError) as exc:
            raise AIOutputInvalid("AI server response has no message content") from exc

    async def transcribe(self, images_png: list[bytes], instruction: str) -> str:
        content: list[dict[str, Any]] = [{"type": "text", "text": instruction}]
        content += [{"type": "image_url", "image_url": {"url": _data_uri(p)}} for p in images_png]
        resp = await self._chat(self.vision_model, [{"role": "user", "content": content}])
        return self._content(resp)[:20000]

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        resp = await self._chat(
            self.model,
            [{"role": "system", "content": system}, {"role": "user", "content": user}],
            response_format={
                "type": "json_schema",
                "json_schema": {"name": "grade", "schema": json_schema, "strict": True},
            },
        )
        return _parse_json(self._content(resp)), resp

    async def ping(self) -> bool:
        return await self._http.get_ok("/v1/models")


class Ollama:
    """Ollama's native `/api/chat` (local development; also usable on an institution host)."""

    def __init__(
        self,
        base_url: str,
        vision_model: str,
        text_model: str,
        timeout_s: float = 300.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self.name = "ollama"
        self.model = text_model
        self.vision_model = vision_model
        self._http = _Http(base_url, {}, timeout_s, transport)

    async def transcribe(self, images_png: list[bytes], instruction: str) -> str:
        resp = await self._http.post(
            "/api/chat",
            {
                "model": self.vision_model,
                "stream": False,
                "options": {"temperature": 0},
                "messages": [
                    {
                        "role": "user",
                        "content": instruction,
                        "images": [base64.b64encode(p).decode() for p in images_png],
                    }
                ],
            },
        )
        return str(resp.get("message", {}).get("content", ""))[:20000]

    async def complete_json(
        self, system: str, user: str, json_schema: dict[str, Any]
    ) -> tuple[dict[str, Any], dict[str, Any]]:
        resp = await self._http.post(
            "/api/chat",
            {
                "model": self.model,
                "stream": False,
                "format": json_schema,
                "options": {"temperature": 0},
                "messages": [
                    {"role": "system", "content": system},
                    {"role": "user", "content": user},
                ],
            },
        )
        return _parse_json(str(resp.get("message", {}).get("content", ""))), resp

    async def ping(self) -> bool:
        return await self._http.get_ok("/api/tags")
