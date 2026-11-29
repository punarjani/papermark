"""Supabase Storage access, server side only (docs/01 §4, docs/06 §5).

The backend holds the Supabase secret key; browsers never get storage credentials. They only
receive short-lived signed URLs for one object:
* upload: a signed upload URL for a quarantine path (Supabase fixes its validity at 2 hours;
  the object is useless until the backend validates and moves it);
* download: a signed GET URL valid for `signed_download_seconds` (default 5 minutes).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Protocol
from urllib.parse import quote

import httpx

from app.config import Settings
from app.core.errors import AppError

logger = logging.getLogger("papermark.storage")

ANSWER_SCRIPTS = "answer-scripts"
EVALUATED_SCRIPTS = "evaluated-scripts"
SCHEME_DOCUMENTS = "scheme-documents"

# Supabase signed upload URLs are valid for 2 hours (not configurable).
UPLOAD_URL_VALIDITY = timedelta(hours=2)


@dataclass(frozen=True)
class SignedUpload:
    url: str
    expires_at: datetime


class ObjectNotFound(Exception):
    pass


class ObjectTooLarge(Exception):
    pass


class Storage(Protocol):
    async def signed_upload_url(self, bucket: str, path: str) -> SignedUpload: ...
    async def signed_download_url(self, bucket: str, path: str, seconds: int) -> str: ...
    async def download(self, bucket: str, path: str, max_bytes: int) -> bytes: ...
    async def move(self, bucket: str, source: str, destination: str) -> None: ...
    async def remove(self, bucket: str, paths: list[str]) -> None: ...
    async def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        """Server-side upload of a NEW object (never overwrites)."""
        ...


def not_configured() -> AppError:
    return AppError(
        503,
        "NOT_CONFIGURED",
        "File storage is not configured on this server (SUPABASE_SECRET_KEY missing)",
    )


class UnconfiguredStorage:
    async def signed_upload_url(self, bucket: str, path: str) -> SignedUpload:
        raise not_configured()

    async def signed_download_url(self, bucket: str, path: str, seconds: int) -> str:
        raise not_configured()

    async def download(self, bucket: str, path: str, max_bytes: int) -> bytes:
        raise not_configured()

    async def move(self, bucket: str, source: str, destination: str) -> None:
        raise not_configured()

    async def remove(self, bucket: str, paths: list[str]) -> None:
        raise not_configured()

    async def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        raise not_configured()


def _object_path(bucket: str, path: str) -> str:
    return f"{quote(bucket)}/{quote(path)}"


class SupabaseStorage:
    def __init__(
        self,
        base_url: str,
        secret_key: str,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout_s: float = 60.0,
    ) -> None:
        self._base = base_url.rstrip("/") + "/storage/v1"
        self._headers = {"apikey": secret_key, "Authorization": f"Bearer {secret_key}"}
        self._transport = transport
        self._timeout = timeout_s

    def _client(self) -> httpx.AsyncClient:
        return httpx.AsyncClient(
            transport=self._transport, timeout=self._timeout, headers=self._headers
        )

    @staticmethod
    def _fail(response: httpx.Response, action: str) -> AppError:
        logger.warning(
            "Storage call failed", extra={"action": action, "status": response.status_code}
        )
        return AppError(502, "UPSTREAM_ERROR", "File storage error")

    async def signed_upload_url(self, bucket: str, path: str) -> SignedUpload:
        try:
            async with self._client() as client:
                r = await client.post(
                    f"{self._base}/object/upload/sign/{_object_path(bucket, path)}",
                    headers={"x-upsert": "false"},
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc
        if r.status_code >= 300:
            raise self._fail(r, "sign_upload")
        relative = str(r.json()["url"])
        return SignedUpload(
            url=self._base + relative, expires_at=datetime.now(UTC) + UPLOAD_URL_VALIDITY
        )

    async def signed_download_url(self, bucket: str, path: str, seconds: int) -> str:
        try:
            async with self._client() as client:
                r = await client.post(
                    f"{self._base}/object/sign/{_object_path(bucket, path)}",
                    json={"expiresIn": seconds},
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc
        if r.status_code in (400, 404):
            raise AppError(404, "NOT_FOUND", "File not found in storage")
        if r.status_code >= 300:
            raise self._fail(r, "sign_download")
        return self._base + str(r.json()["signedURL"])

    async def download(self, bucket: str, path: str, max_bytes: int) -> bytes:
        try:
            async with (
                self._client() as client,
                client.stream("GET", f"{self._base}/object/{_object_path(bucket, path)}") as r,
            ):
                if r.status_code in (400, 404):
                    raise ObjectNotFound(path)
                if r.status_code >= 300:
                    raise self._fail(r, "download")
                data = bytearray()
                async for chunk in r.aiter_bytes():
                    data.extend(chunk)
                    if len(data) > max_bytes:
                        raise ObjectTooLarge(path)
                return bytes(data)
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc

    async def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        try:
            async with self._client() as client:
                r = await client.post(
                    f"{self._base}/object/{_object_path(bucket, path)}",
                    content=data,
                    headers={"x-upsert": "false", "content-type": content_type},
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc
        if r.status_code >= 300:
            raise self._fail(r, "upload")

    async def move(self, bucket: str, source: str, destination: str) -> None:
        try:
            async with self._client() as client:
                r = await client.post(
                    f"{self._base}/object/move",
                    json={"bucketId": bucket, "sourceKey": source, "destinationKey": destination},
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc
        if r.status_code >= 300:
            raise self._fail(r, "move")

    async def remove(self, bucket: str, paths: list[str]) -> None:
        if not paths:
            return
        try:
            async with self._client() as client:
                r = await client.request(
                    "DELETE", f"{self._base}/object/{quote(bucket)}", json={"prefixes": paths}
                )
        except httpx.HTTPError as exc:
            raise AppError(502, "UPSTREAM_ERROR", "File storage unreachable") from exc
        if r.status_code >= 300 and r.status_code != 404:
            raise self._fail(r, "remove")


def build_storage(settings: Settings) -> Storage:
    if settings.supabase_url and settings.supabase_secret_key:
        return SupabaseStorage(
            settings.supabase_url, settings.supabase_secret_key.get_secret_value()
        )
    return UnconfiguredStorage()
