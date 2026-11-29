"""Access-token verification: signature, claims and algorithm handling (docs/05 Phase 1 tests:
token tampering, expired token, wrong audience)."""

from __future__ import annotations

import base64
import json
import uuid

import jwt
import pytest

from app.core.security import TokenError, TokenVerifier, claims_json
from tests.conftest import auth_settings
from tests.support.auth import SigningKeys, new_signing_keys


@pytest.fixture
def keys() -> SigningKeys:
    return new_signing_keys()


@pytest.fixture
def verifier(keys: SigningKeys) -> TokenVerifier:
    return TokenVerifier(auth_settings(), keys.fetcher())


async def test_valid_token(keys: SigningKeys, verifier: TokenVerifier) -> None:
    sub = uuid.uuid4()
    claims = await verifier.verify(keys.token(sub, email="a@example.test"))
    assert claims.sub == sub
    assert claims.email == "a@example.test"
    assert json.loads(claims_json(claims)) == {
        "sub": str(sub),
        "role": "authenticated",
        "aud": "authenticated",
    }


@pytest.mark.parametrize(
    ("kwargs", "reason"),
    [
        ({"expires_in": -120}, "expired"),
        ({"overrides": {"aud": "anon"}}, "InvalidAudience"),
        ({"overrides": {"iss": "https://evil.example/auth/v1"}}, "InvalidIssuer"),
        ({"overrides": {"role": "anon"}}, "not a user session"),
        ({"overrides": {"role": "service_role"}}, "not a user session"),
        ({"overrides": {"sub": "not-a-uuid"}}, "invalid subject"),
        ({"drop": ("exp",)}, "MissingRequiredClaim"),
        ({"drop": ("sub",)}, "MissingRequiredClaim"),
        ({"drop": ("iat",)}, "MissingRequiredClaim"),
        ({"kid": "unknown-kid"}, "unknown signing key"),
    ],
)
async def test_rejected_claims(
    keys: SigningKeys, verifier: TokenVerifier, kwargs: dict[str, object], reason: str
) -> None:
    with pytest.raises(TokenError, match=reason):
        await verifier.verify(keys.token(uuid.uuid4(), **kwargs))  # type: ignore[arg-type]


async def test_signed_by_another_key(keys: SigningKeys, verifier: TokenVerifier) -> None:
    token = keys.token(uuid.uuid4(), key=keys.other_private_key)
    with pytest.raises(TokenError, match="InvalidSignature"):
        await verifier.verify(token)


async def test_tampered_payload_is_rejected(keys: SigningKeys, verifier: TokenVerifier) -> None:
    header, payload, signature = keys.token(uuid.uuid4()).split(".")
    body = json.loads(base64.urlsafe_b64decode(payload + "=" * (-len(payload) % 4)))
    body["sub"] = str(uuid.uuid4())  # impersonation attempt
    forged = base64.urlsafe_b64encode(json.dumps(body).encode()).rstrip(b"=").decode()
    with pytest.raises(TokenError):
        await verifier.verify(f"{header}.{forged}.{signature}")


async def test_alg_none_is_rejected(verifier: TokenVerifier) -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "aud": "authenticated", "role": "authenticated"},
        key=None,  # type: ignore[arg-type]  # unsigned token on purpose
        algorithm="none",
    )
    with pytest.raises(TokenError, match="unsupported"):
        await verifier.verify(token)


async def test_hs256_rejected_when_no_shared_secret(verifier: TokenVerifier) -> None:
    token = jwt.encode(
        {"sub": str(uuid.uuid4()), "aud": "authenticated", "role": "authenticated"},
        key="guessable-secret-of-at-least-32-bytes!!",
        algorithm="HS256",
    )
    with pytest.raises(TokenError, match="unsupported"):
        await verifier.verify(token)


async def test_hs256_accepted_only_with_configured_secret(keys: SigningKeys) -> None:
    secret = "test-only-shared-secret-0123456789abcdef"  # noqa: S105 - synthetic
    verifier = TokenVerifier(auth_settings(supabase_jwt_secret=secret), keys.fetcher())
    sub = uuid.uuid4()
    token = keys.token(sub, key=secret, algorithm="HS256")
    assert (await verifier.verify(token)).sub == sub


async def test_algorithm_confusion_is_rejected(keys: SigningKeys) -> None:
    """A token claiming RS256 must not be checked against the ES256 key."""
    verifier = TokenVerifier(auth_settings(), keys.fetcher())
    token = keys.token(uuid.uuid4())
    header, payload, signature = token.split(".")
    hdr = json.loads(base64.urlsafe_b64decode(header + "=" * (-len(header) % 4)))
    hdr["alg"] = "RS256"
    new_header = base64.urlsafe_b64encode(json.dumps(hdr).encode()).rstrip(b"=").decode()
    with pytest.raises(TokenError, match="does not match"):
        await verifier.verify(f"{new_header}.{payload}.{signature}")


@pytest.mark.parametrize("token", ["", "abc", "a.b.c", "x" * 9000])
async def test_malformed(verifier: TokenVerifier, token: str) -> None:
    with pytest.raises(TokenError):
        await verifier.verify(token)


async def test_jwks_cached(keys: SigningKeys, verifier: TokenVerifier) -> None:
    for _ in range(5):
        await verifier.verify(keys.token(uuid.uuid4()))
    assert keys.fetch_count == 1


async def test_unknown_kid_does_not_hammer_jwks(keys: SigningKeys, verifier: TokenVerifier) -> None:
    await verifier.verify(keys.token(uuid.uuid4()))
    for _ in range(5):
        with pytest.raises(TokenError):
            await verifier.verify(keys.token(uuid.uuid4(), kid=f"rotated-{uuid.uuid4()}"))
    assert keys.fetch_count == 1  # refetch is rate-limited


async def test_unconfigured_verifier_rejects_everything(keys: SigningKeys) -> None:
    verifier = TokenVerifier(auth_settings(supabase_jwt_issuer=None, supabase_jwks_url=None))
    with pytest.raises(TokenError, match="not configured"):
        await verifier.verify(keys.token(uuid.uuid4()))
