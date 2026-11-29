"""Application configuration.

All configuration comes from environment variables (or a local, git-ignored `.env`).
No secret has a default value. Production settings are validated at startup so a
misconfigured deployment fails fast instead of running insecurely.
"""

from __future__ import annotations

from functools import lru_cache
from typing import Annotated, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

Environment = Literal["development", "test", "staging", "production"]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        env_file_encoding="utf-8",
        extra="ignore",
        case_sensitive=False,
    )

    environment: Environment = "development"
    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR"] = "INFO"
    api_prefix: str = "/api/v1"
    expose_docs: bool = False

    # Database (Supabase Postgres). Use the Supavisor *session* pooler URL (port 5432)
    # on Render: the direct connection host is IPv6-only.
    database_url: SecretStr | None = None
    database_ssl: bool = True
    database_pool_size: int = Field(default=5, ge=1, le=50)
    database_max_overflow: int = Field(default=5, ge=0, le=50)

    # Browser origins allowed to call the API. Comma-separated in the environment.
    cors_origins: Annotated[list[str], NoDecode] = Field(default_factory=list)

    # Supabase. URL, issuer and JWKS URL are required in deployed environments (Phase 1+).
    supabase_url: str | None = None
    # Server-only key for the Auth Admin API (invites, bans). Optional: without it the API
    # runs, and teacher invitation endpoints answer 503 NOT_CONFIGURED.
    supabase_secret_key: SecretStr | None = None
    supabase_jwt_issuer: str | None = None
    supabase_jwks_url: str | None = None
    # Legacy HS256 shared secret. Only for projects that still sign with it; asymmetric
    # JWKS keys are preferred and used when present.
    supabase_jwt_secret: SecretStr | None = None
    jwt_audience: str = "authenticated"
    jwks_cache_seconds: int = Field(default=600, ge=30, le=86400)
    # Where invite / password-reset emails send users (frontend route that sets a password).
    auth_redirect_url: str | None = None

    # Uploads (docs/06 §5). Supabase Free caps objects at 50 MB.
    upload_max_file_mb: int = Field(default=40, ge=1, le=50)
    upload_max_pages: int = Field(default=200, ge=1, le=2000)
    signed_download_seconds: int = Field(default=300, ge=30, le=3600)
    # Requests per minute per session (docs/06 §7); 0 disables (not for deployed environments).
    rate_limit_per_minute: int = Field(default=120, ge=0, le=10_000)

    # Background jobs. On Render Free the runner lives inside the API process.
    run_jobs_in_process: bool = False
    job_poll_seconds: float = Field(default=5.0, ge=0.5, le=300)

    # AI provider layer: "none" keeps the whole application fully usable without AI.
    ai_provider: Literal["none", "ollama", "institution", "hosted"] = "none"
    ai_vision_model: str = "qwen2.5vl:7b"
    ai_text_model: str = "qwen2.5vl:7b"
    ai_timeout_seconds: float = Field(default=180.0, ge=5, le=1800)
    ai_render_dpi: int = Field(default=150, ge=72, le=300)
    ai_max_pages_per_question: int = Field(default=4, ge=1, le=20)
    ai_ocr: Literal["paddle", "none"] = "paddle"
    ollama_base_url: str = "http://127.0.0.1:11434"
    # Institution GPU server (vLLM or Ollama, OpenAI-compatible, private network + API key).
    institution_ai_base_url: str | None = None
    institution_ai_api_key: SecretStr | None = None
    # Optional hosted adapter: refuses to run without a recorded institutional approval.
    hosted_ai_base_url: str | None = None
    hosted_ai_api_key: SecretStr | None = None

    # Google Classroom / Forms (Phase 10). All optional: manual upload never depends on them.
    # TOKEN_ENCRYPTION_KEY: 32 random bytes, base64url (encrypts Google refresh tokens).
    token_encryption_key: SecretStr | None = None
    google_client_id: str | None = None
    google_client_secret: SecretStr | None = None
    # Must be the API's callback: https://<api>/api/v1/integrations/google/oauth/callback
    google_redirect_uri: str | None = None
    # Where the browser lands after connecting (frontend page).
    google_post_connect_url: str | None = None
    google_max_import_files: int = Field(default=500, ge=1, le=5000)

    @field_validator("cors_origins", mode="before")
    @classmethod
    def _split_origins(cls, value: object) -> object:
        if isinstance(value, str):
            return [o.strip().rstrip("/") for o in value.split(",") if o.strip()]
        return value

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalise_db_url(cls, value: object) -> object:
        """Accept the `postgresql://` URL Supabase shows and select the asyncpg driver."""
        if isinstance(value, str):
            value = value.strip()
            if not value:
                return None
            for prefix in ("postgres://", "postgresql://"):
                if value.startswith(prefix):
                    return "postgresql+asyncpg://" + value[len(prefix) :]
        return value

    @model_validator(mode="after")
    def _validate_deployed(self) -> Settings:
        if self.environment in ("staging", "production"):
            problems: list[str] = []
            if self.database_url is None:
                problems.append("DATABASE_URL is required")
            if not self.database_ssl:
                problems.append("DATABASE_SSL must be true")
            if not self.cors_origins:
                problems.append("CORS_ORIGINS must list the frontend origin(s)")
            if any(o == "*" or not o.startswith("https://") for o in self.cors_origins):
                problems.append("CORS_ORIGINS must be explicit https:// origins (no '*')")
            for name in ("supabase_url", "supabase_jwt_issuer", "supabase_jwks_url"):
                value = getattr(self, name)
                if not value:
                    problems.append(f"{name.upper()} is required")
                elif not value.startswith("https://"):
                    problems.append(f"{name.upper()} must be an https:// URL")
            if self.auth_redirect_url and not self.auth_redirect_url.startswith("https://"):
                problems.append("AUTH_REDIRECT_URL must be an https:// URL")
            if problems:
                raise ValueError("Invalid deployed configuration: " + "; ".join(problems))
        return self

    @property
    def is_production(self) -> bool:
        return self.environment == "production"

    @property
    def auth_admin_configured(self) -> bool:
        return bool(self.supabase_url and self.supabase_secret_key)


@lru_cache
def get_settings() -> Settings:
    return Settings()
