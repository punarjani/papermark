"""In-memory stand-in for Supabase Storage (tests only)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta

from app.core.errors import AppError
from app.storage.client import ObjectNotFound, ObjectTooLarge, SignedUpload


@dataclass
class FakeStorage:
    objects: dict[tuple[str, str], bytes] = field(default_factory=dict)
    calls: list[tuple[str, str, str]] = field(default_factory=list)
    fail_move: bool = False

    def put(self, bucket: str, path: str, data: bytes) -> None:
        """What the browser does with a signed upload URL."""
        self.objects[(bucket, path)] = data

    @staticmethod
    def path_from_upload_url(url: str) -> tuple[str, str]:
        rest = url.split("/upload/", 1)[1].split("?", 1)[0]
        bucket, path = rest.split("/", 1)
        return bucket, path

    async def signed_upload_url(self, bucket: str, path: str) -> SignedUpload:
        self.calls.append(("sign_upload", bucket, path))
        return SignedUpload(
            url=f"https://storage.test/upload/{bucket}/{path}?token=t",
            expires_at=datetime.now(UTC) + timedelta(hours=2),
        )

    async def signed_download_url(self, bucket: str, path: str, seconds: int) -> str:
        self.calls.append(("sign_download", bucket, path))
        if (bucket, path) not in self.objects:
            raise AppError(404, "NOT_FOUND", "File not found in storage")
        return f"https://storage.test/download/{bucket}/{path}?expires={seconds}"

    async def download(self, bucket: str, path: str, max_bytes: int) -> bytes:
        self.calls.append(("download", bucket, path))
        data = self.objects.get((bucket, path))
        if data is None:
            raise ObjectNotFound(path)
        if len(data) > max_bytes:
            raise ObjectTooLarge(path)
        return data

    async def move(self, bucket: str, source: str, destination: str) -> None:
        self.calls.append(("move", bucket, f"{source}->{destination}"))
        if self.fail_move:
            raise AppError(502, "UPSTREAM_ERROR", "File storage error")
        if (bucket, destination) in self.objects:
            raise AppError(502, "UPSTREAM_ERROR", "destination exists")
        self.objects[(bucket, destination)] = self.objects.pop((bucket, source))

    async def upload(self, bucket: str, path: str, data: bytes, content_type: str) -> None:
        self.calls.append(("upload", bucket, path))
        if (bucket, path) in self.objects:
            raise AppError(502, "UPSTREAM_ERROR", "object exists")
        self.objects[(bucket, path)] = data

    async def remove(self, bucket: str, paths: list[str]) -> None:
        for path in paths:
            self.calls.append(("remove", bucket, path))
            self.objects.pop((bucket, path), None)
