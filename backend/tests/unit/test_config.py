from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.conftest import make_settings

SUPABASE: dict[str, object] = {
    "supabase_url": "https://ref.supabase.co",
    "supabase_jwt_issuer": "https://ref.supabase.co/auth/v1",
    "supabase_jwks_url": "https://ref.supabase.co/auth/v1/.well-known/jwks.json",
}


def test_supabase_url_normalised_to_asyncpg() -> None:
    s = make_settings(database_url="postgresql://u:p@host:5432/postgres")
    assert s.database_url is not None
    assert s.database_url.get_secret_value() == "postgresql+asyncpg://u:p@host:5432/postgres"


def test_database_url_is_secret_in_repr() -> None:
    s = make_settings(database_url="postgresql://u:topsecret@host/db")
    assert "topsecret" not in repr(s)


def test_cors_origins_parsed_from_comma_string() -> None:
    s = make_settings(cors_origins="https://a.example.edu, https://b.example.edu/")
    assert s.cors_origins == ["https://a.example.edu", "https://b.example.edu"]


@pytest.mark.parametrize(
    ("overrides", "fragment"),
    [
        ({"database_url": None}, "DATABASE_URL"),
        ({"database_ssl": False}, "DATABASE_SSL"),
        ({"cors_origins": []}, "CORS_ORIGINS must list"),
        ({"cors_origins": ["*"]}, "no '*'"),
        ({"cors_origins": ["http://insecure.example.edu"]}, "https://"),
        ({"supabase_url": None}, "SUPABASE_URL is required"),
        ({"supabase_jwt_issuer": None}, "SUPABASE_JWT_ISSUER is required"),
        ({"supabase_jwks_url": None}, "SUPABASE_JWKS_URL is required"),
        ({"supabase_jwks_url": "http://x.supabase.co/jwks"}, "SUPABASE_JWKS_URL must be an https"),
        ({"auth_redirect_url": "http://localhost/x"}, "AUTH_REDIRECT_URL must be an https"),
    ],
)
def test_production_config_is_validated(overrides: dict[str, object], fragment: str) -> None:
    base: dict[str, object] = {
        "environment": "production",
        "database_url": "postgresql://u:p@host/db",
        "database_ssl": True,
        "cors_origins": ["https://papermark.example.edu"],
        **SUPABASE,
    }
    base.update(overrides)
    with pytest.raises(ValidationError, match=fragment):
        make_settings(**base)


def test_valid_production_config() -> None:
    s = make_settings(
        environment="production",
        database_url="postgresql://u:p@host/db",
        database_ssl=True,
        cors_origins=["https://papermark.example.edu"],
        **SUPABASE,
    )
    assert s.is_production
    assert not s.auth_admin_configured  # secret key is optional
    assert s.ai_provider == "none"
