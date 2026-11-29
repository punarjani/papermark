"""A small stand-in for Google's OAuth, Classroom, Forms and Drive APIs (tests only).

Data shapes follow the public API responses. Synthetic students and files only."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qs, urlparse

import httpx


@dataclass
class FakeGoogle:
    email: str = "synthetic.admin@example.test"
    access_token: str = "ya29.synthetic"  # noqa: S105 - fake token for tests
    refresh_token: str = "1//synthetic-refresh"  # noqa: S105 - fake token for tests
    granted: list[str] = field(default_factory=list)  # empty = all requested
    files: dict[str, tuple[str, str, bytes]] = field(
        default_factory=dict
    )  # id → (name, mime, data)
    submissions: list[dict[str, Any]] = field(default_factory=list)
    profiles: dict[str, dict[str, Any]] = field(default_factory=dict)
    form: dict[str, Any] = field(default_factory=dict)
    responses: list[dict[str, Any]] = field(default_factory=list)
    revoked: list[str] = field(default_factory=list)
    calls: list[str] = field(default_factory=list)
    fail_refresh: str | None = None  # "invalid_grant" | "503"
    seen_verifier: str | None = None
    last_scope: str = ""

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        url = request.url
        path = url.path
        self.calls.append(f"{request.method} {url.host}{path}")
        auth = request.headers.get("authorization", "")
        if url.host == "oauth2.googleapis.com" and path == "/token":
            form = parse_qs(request.content.decode())
            if form["grant_type"] == ["authorization_code"]:
                self.seen_verifier = form.get("code_verifier", [""])[0]
                if form["code"] != ["good-code"]:
                    return httpx.Response(400, json={"error": "invalid_grant"})
                return httpx.Response(
                    200,
                    json={
                        "access_token": self.access_token,
                        "refresh_token": self.refresh_token,
                        "scope": " ".join(self.granted) or self.last_scope,
                        "token_type": "Bearer",
                    },
                )
            if self.fail_refresh == "invalid_grant":
                return httpx.Response(400, json={"error": "invalid_grant"})
            if self.fail_refresh == "503":
                return httpx.Response(503)
            assert form["refresh_token"] == [self.refresh_token]
            return httpx.Response(200, json={"access_token": self.access_token, "expires_in": 3599})
        if url.host == "oauth2.googleapis.com" and path == "/revoke":
            self.revoked.append(parse_qs(request.content.decode())["token"][0])
            return httpx.Response(200, json={})
        if auth != f"Bearer {self.access_token}":
            return httpx.Response(401, json={"error": "unauthenticated"})
        if path == "/v1/userinfo":
            return httpx.Response(200, json={"email": self.email, "email_verified": True})
        if url.host == "classroom.googleapis.com":
            if path == "/v1/courses":
                return httpx.Response(
                    200,
                    json={"courses": [{"id": "c1", "name": "Synthetic Physics", "section": "A"}]},
                )
            if path == "/v1/courses/c1/courseWork":
                return httpx.Response(
                    200,
                    json={
                        "courseWork": [
                            {"id": "w1", "title": "Midterm answer scripts", "state": "PUBLISHED"}
                        ]
                    },
                )
            if path == "/v1/courses/c1/courseWork/w1/studentSubmissions":
                page = url.params.get("pageToken")
                half = len(self.submissions) // 2
                if page is None and half:
                    return httpx.Response(
                        200,
                        json={"studentSubmissions": self.submissions[:half], "nextPageToken": "p2"},
                    )
                rest = self.submissions[half:] if page else self.submissions
                return httpx.Response(200, json={"studentSubmissions": rest})
            if path.startswith("/v1/userProfiles/"):
                p = self.profiles.get(path.rsplit("/", 1)[1])
                return httpx.Response(200, json=p) if p else httpx.Response(404, json={})
        if url.host == "forms.googleapis.com":
            if path.endswith("/responses"):
                return httpx.Response(200, json={"responses": self.responses})
            if path.startswith("/v1/forms/") and self.form:
                return httpx.Response(200, json=self.form)
            return httpx.Response(404, json={})
        if url.host == "www.googleapis.com" and path.startswith("/drive/v3/files/"):
            fid = path.rsplit("/", 1)[1]
            if fid not in self.files:
                return httpx.Response(404, json={})
            name, mime, data = self.files[fid]
            if url.params.get("alt") == "media":
                return httpx.Response(200, content=data)
            return httpx.Response(
                200, json={"id": fid, "name": name, "mimeType": mime, "size": str(len(data))}
            )
        return httpx.Response(404, json={"error": f"unexpected {path}"})


def consent_params(url: str) -> dict[str, str]:
    q = parse_qs(urlparse(url).query)
    return {k: v[0] for k, v in q.items()}


def dumps(o: Any) -> str:
    return json.dumps(o)
