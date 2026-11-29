"""Test-only signing keys and token minting. Keys are generated per test session in memory;
nothing here resembles or replaces real Supabase credentials."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any

import jwt
from cryptography.hazmat.primitives.asymmetric import ec
from jwt.algorithms import ECAlgorithm

from app.integrations.supabase_auth import AuthUser

ISSUER = "https://test-project.supabase.co/auth/v1"
AUDIENCE = "authenticated"
KID = "test-key-1"


@dataclass
class SigningKeys:
    private_key: ec.EllipticCurvePrivateKey
    kid: str = KID
    other_private_key: ec.EllipticCurvePrivateKey = field(
        default_factory=lambda: ec.generate_private_key(ec.SECP256R1())
    )
    fetch_count: int = 0

    def jwks(self) -> dict[str, Any]:
        public = json.loads(ECAlgorithm.to_jwk(self.private_key.public_key()))
        public.update({"kid": self.kid, "alg": "ES256", "use": "sig"})
        return {"keys": [public]}

    def fetcher(self) -> Callable[[], Awaitable[dict[str, Any]]]:
        async def fetch() -> dict[str, Any]:
            self.fetch_count += 1
            return self.jwks()

        return fetch

    def token(
        self,
        sub: uuid.UUID | str,
        *,
        email: str | None = "user@example.test",
        expires_in: int = 3600,
        overrides: dict[str, Any] | None = None,
        kid: str | None = None,
        key: Any = None,
        algorithm: str = "ES256",
        drop: tuple[str, ...] = (),
    ) -> str:
        now = int(time.time())
        claims: dict[str, Any] = {
            "sub": str(sub),
            "aud": AUDIENCE,
            "iss": ISSUER,
            "iat": now,
            "exp": now + expires_in,
            "role": "authenticated",
            "email": email,
            "aal": "aal1",
            "session_id": str(uuid.uuid4()),
        }
        claims.update(overrides or {})
        for name in drop:
            claims.pop(name, None)
        return jwt.encode(
            claims,
            key if key is not None else self.private_key,
            algorithm=algorithm,
            headers={"kid": kid or self.kid},
        )


def new_signing_keys() -> SigningKeys:
    return SigningKeys(private_key=ec.generate_private_key(ec.SECP256R1()))


CreateAuthUser = Callable[[uuid.UUID, str], Awaitable[None]]


@dataclass
class FakeAuthAdmin:
    """In-memory stand-in for the Supabase Auth Admin API. `create_auth_user` inserts the
    matching auth.users row in the test database so the profiles foreign key holds."""

    create_auth_user: CreateAuthUser
    users: dict[uuid.UUID, AuthUser] = field(default_factory=dict)
    calls: list[tuple[str, Any]] = field(default_factory=list)
    banned: set[uuid.UUID] = field(default_factory=set)
    fail_ban: bool = False
    # Return this id from invite instead of a fresh one (to provoke a profile conflict).
    force_invite_id: uuid.UUID | None = None

    async def invite(self, email: str, redirect_to: str | None) -> AuthUser:
        self.calls.append(("invite", {"email": email, "redirect_to": redirect_to}))
        for user in self.users.values():
            if user.email == email:
                if user.confirmed:
                    from app.core.errors import AppError

                    raise AppError(409, "CONFLICT", "A login already exists for this email")
                return user
        user_id = self.force_invite_id or uuid.uuid4()
        if self.force_invite_id is None:
            await self.create_auth_user(user_id, email)
        user = AuthUser(id=user_id, email=email, confirmed=False)
        self.users[user_id] = user
        return user

    async def get_user(self, user_id: uuid.UUID) -> AuthUser | None:
        self.calls.append(("get_user", user_id))
        return self.users.get(user_id)

    async def set_banned(self, user_id: uuid.UUID, banned: bool) -> None:
        self.calls.append(("ban" if banned else "unban", user_id))
        if self.fail_ban:
            from app.core.errors import AppError

            raise AppError(502, "UPSTREAM_ERROR", "Authentication service error")
        (self.banned.add if banned else self.banned.discard)(user_id)

    async def delete_user(self, user_id: uuid.UUID) -> None:
        self.calls.append(("delete_user", user_id))
        self.users.pop(user_id, None)

    async def send_password_reset(self, email: str, redirect_to: str | None) -> None:
        self.calls.append(("recover", {"email": email, "redirect_to": redirect_to}))

    def call_names(self) -> list[str]:
        return [name for name, _ in self.calls]
