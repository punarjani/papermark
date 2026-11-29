"""Supabase access-token verification (docs/06-security-strategy.md §2).

Every request token is checked for: a signature from the project's JWKS (asymmetric keys,
refreshed when an unknown `kid` appears) or, only if configured, the legacy HS256 secret;
`exp` / `iat` / `nbf`; `iss`; `aud = authenticated`; a UUID `sub`; and Supabase's `role`
claim being `authenticated` (anon-key tokens are rejected).

Roles are NOT taken from the token. The application role lives in `profiles.role`.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import httpx
import jwt
from jwt import PyJWK

from app.config import Settings

logger = logging.getLogger("papermark.auth")

ASYMMETRIC_ALGORITHMS = frozenset({"ES256", "RS256", "EdDSA"})
# Do not hammer the JWKS endpoint when tokens with random `kid`s arrive.
MIN_REFRESH_INTERVAL_S = 30.0
LEEWAY_S = 30

JwksFetcher = Callable[[], Awaitable[dict[str, Any]]]


class TokenError(Exception):
    """The token is missing, malformed, expired or not trusted. Message is safe to log."""


@dataclass(frozen=True)
class TokenClaims:
    sub: uuid.UUID
    email: str | None
    session_id: str | None
    aal: str | None
    raw: dict[str, Any] = field(repr=False)


def http_jwks_fetcher(url: str, timeout_s: float = 5.0) -> JwksFetcher:
    async def fetch() -> dict[str, Any]:
        async with httpx.AsyncClient(timeout=timeout_s) as client:
            response = await client.get(url)
            response.raise_for_status()
            data = response.json()
        if not isinstance(data, dict) or not isinstance(data.get("keys"), list):
            raise TokenError("JWKS document has no keys")
        return data

    return fetch


class JwksCache:
    """Caches signing keys by `kid`; refetches on expiry or on an unknown `kid`."""

    def __init__(self, fetcher: JwksFetcher, ttl_s: float) -> None:
        self._fetcher = fetcher
        self._ttl_s = ttl_s
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at = 0.0
        self._lock = asyncio.Lock()

    async def _refresh(self) -> None:
        document = await self._fetcher()
        keys: dict[str, PyJWK] = {}
        for jwk in document["keys"]:
            kid = jwk.get("kid")
            if not kid or jwk.get("use", "sig") != "sig":
                continue
            try:
                keys[kid] = PyJWK(jwk)
            except jwt.PyJWTError:
                logger.warning("Ignoring unusable JWKS key", extra={"kid": kid})
        self._keys = keys
        self._fetched_at = time.monotonic()

    async def get(self, kid: str) -> PyJWK:
        now = time.monotonic()
        expired = now - self._fetched_at > self._ttl_s
        if expired or (kid not in self._keys and now - self._fetched_at > MIN_REFRESH_INTERVAL_S):
            async with self._lock:
                if time.monotonic() - self._fetched_at > MIN_REFRESH_INTERVAL_S or not self._keys:
                    try:
                        await self._refresh()
                    except (httpx.HTTPError, ValueError, TokenError) as exc:
                        logger.warning("JWKS refresh failed", extra={"error": type(exc).__name__})
                        if not self._keys:
                            raise TokenError("signing keys unavailable") from exc
        key = self._keys.get(kid)
        if key is None:
            raise TokenError("unknown signing key")
        return key


class TokenVerifier:
    def __init__(self, settings: Settings, jwks_fetcher: JwksFetcher | None = None) -> None:
        self._issuer = settings.supabase_jwt_issuer
        self._audience = settings.jwt_audience
        self._hs_secret = (
            settings.supabase_jwt_secret.get_secret_value()
            if settings.supabase_jwt_secret
            else None
        )
        fetcher = jwks_fetcher
        if fetcher is None and settings.supabase_jwks_url:
            fetcher = http_jwks_fetcher(settings.supabase_jwks_url)
        self._jwks = JwksCache(fetcher, settings.jwks_cache_seconds) if fetcher else None

    @property
    def configured(self) -> bool:
        return bool(self._issuer) and (self._jwks is not None or self._hs_secret is not None)

    async def verify(self, token: str) -> TokenClaims:
        if not self.configured:
            raise TokenError("token verification is not configured")
        if not token or len(token) > 8192:
            raise TokenError("malformed token")
        try:
            header = jwt.get_unverified_header(token)
        except jwt.PyJWTError as exc:
            raise TokenError("malformed token") from exc

        alg = header.get("alg")
        key: Any
        if alg in ASYMMETRIC_ALGORITHMS and self._jwks is not None:
            kid = header.get("kid")
            if not isinstance(kid, str):
                raise TokenError("token has no key id")
            jwk = await self._jwks.get(kid)
            if jwk.algorithm_name != alg:
                raise TokenError("algorithm does not match signing key")
            key = jwk.key
        elif alg == "HS256" and self._hs_secret is not None:
            key = self._hs_secret
        else:
            # Includes "none" and any algorithm we did not configure.
            raise TokenError("unsupported token algorithm")

        try:
            claims: dict[str, Any] = jwt.decode(
                token,
                key=key,
                algorithms=[alg],
                audience=self._audience,
                issuer=self._issuer,
                leeway=LEEWAY_S,
                options={"require": ["exp", "iat", "sub", "aud", "iss"]},
            )
        except jwt.ExpiredSignatureError as exc:
            raise TokenError("token expired") from exc
        except jwt.PyJWTError as exc:
            raise TokenError(f"invalid token ({type(exc).__name__})") from exc

        if claims.get("role") != "authenticated":
            raise TokenError("token is not a user session")
        try:
            sub = uuid.UUID(str(claims["sub"]))
        except ValueError as exc:
            raise TokenError("invalid subject") from exc
        email = claims.get("email")
        session_id = claims.get("session_id")
        aal = claims.get("aal")
        return TokenClaims(
            sub=sub,
            email=email if isinstance(email, str) else None,
            session_id=session_id if isinstance(session_id, str) else None,
            aal=aal if isinstance(aal, str) else None,
            raw=claims,
        )


def claims_json(claims: TokenClaims) -> str:
    """The subset of claims handed to Postgres as request.jwt.claims (for auth.uid())."""
    return json.dumps({"sub": str(claims.sub), "role": "authenticated", "aud": "authenticated"})
