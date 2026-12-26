"""Application settings loaded from environment variables and `.env`.

No database credentials, passwords, or API keys are hardcoded here.
Supabase PostgreSQL is the primary database target, while local PostgreSQL
remains fully supported through the same `DATABASE_URL` setting.
"""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

PoolMode = Literal["auto", "session", "transaction"]
SSLMode = Literal["", "disable", "allow", "prefer", "require", "verify-ca", "verify-full"]

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    """Typed environment configuration for Twiggy Genie backend."""

    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env",
        env_file_encoding="utf-8",
        case_sensitive=False,
        extra="ignore",
    )

    # Application
    app_name: str = "Twiggy Genie API"
    app_env: Literal["development", "staging", "production", "test"] = "development"
    app_debug: bool = False
    expose_api_docs: bool | None = Field(
        default=None,
        description=(
            "Expose /docs, /redoc, and /openapi.json. "
            "When unset (None), enabled in non-production environments and disabled in production."
        ),
    )
    log_level: str = "INFO"
    api_prefix: str = "/api"
    cors_allowed_origins: str = "http://localhost:3000,http://localhost:5173"

    # Database (configured via .env — never hardcoded)
    database_url: str | None = Field(
        default=None,
        description="Primary SQLAlchemy database URL (Supabase PostgreSQL or local PostgreSQL).",
    )
    direct_database_url: str | None = Field(
        default=None,
        description=(
            "Optional direct/session-pooler PostgreSQL URL used for Alembic migrations "
            "when DATABASE_URL points to Supavisor/PgBouncer transaction pooler (port 6543)."
        ),
    )
    test_database_url: str | None = Field(
        default=None,
        description="Optional live PostgreSQL URL used exclusively by integration tests.",
    )

    # Pooling & SSL configuration
    db_pool_mode: PoolMode = Field(
        default="auto",
        description=(
            "Connection pooling mode: 'auto' detects port 6543 / transaction poolers; "
            "'transaction' forces NullPool and disables prepared statements; "
            "'session' uses QueuePool."
        ),
    )
    db_ssl_mode: SSLMode = Field(
        default="",
        description=(
            "Optional explicit SSL mode override (e.g. 'require', 'verify-full'). "
            "When empty, Supabase hosts automatically default to 'require'."
        ),
    )
    db_pool_size: int = Field(default=5, ge=1, le=50)
    db_max_overflow: int = Field(default=5, ge=0, le=50)
    db_pool_timeout: int = Field(default=30, ge=1, le=120)
    db_pool_recycle: int = Field(default=300, ge=30, le=3600)
    db_echo: bool = False

    # Dataset location
    dataset_dir: Path = Field(default=PROJECT_ROOT / "data" / "twiggy_genie_v1")

    # Business rules & safety thresholds
    high_value_order_threshold: int = Field(default=2000, ge=1)
    default_delivery_fee: int = Field(default=40, ge=0)
    tax_rate: float = Field(default=0.05, ge=0.0, le=0.5)
    default_currency: str = "INR"

    # Security / Supabase Auth configuration
    secret_key: str | None = None
    access_token_expire_minutes: int = Field(default=60, ge=1)
    supabase_url: str | None = Field(
        default=None,
        description="Supabase project URL (e.g. https://<ref>.supabase.co) for JWT verification.",
    )
    supabase_jwks_url: str | None = Field(
        default=None,
        description="Optional override for Supabase Auth JWKS URL.",
    )
    supabase_jwt_issuer: str | None = Field(
        default=None,
        description="Optional override for expected JWT issuer claim (iss).",
    )
    supabase_jwt_audience: str = Field(
        default="authenticated",
        description="Expected JWT audience claim (aud) for Supabase user access tokens.",
    )
    supabase_jwt_secret: str | None = Field(
        default=None,
        description="Optional legacy HS256 JWT secret fallback (prefer asymmetric JWKS).",
    )
    auth_jwt_leeway_seconds: int = Field(default=10, ge=0, le=120)

    # LLM / Agent configuration (Phase 6)
    llm_provider: str = "openai"
    openai_api_key: str | None = None
    openai_model: str = "gpt-4o-mini"
    openai_timeout_seconds: float = Field(default=20.0, gt=0.0, le=120.0)
    agent_max_tool_calls: int = Field(default=6, ge=1, le=20)

    # Optional routing provider (ETA stays provisional until configured)
    routing_provider: str = "provisional_haversine"
    routing_api_key: str | None = None

    # API rate limiting (single-process sliding window; use edge WAF or Redis for multi-worker)
    rate_limit_enabled: bool = True
    rate_limit_window_seconds: int = Field(default=60, ge=1, le=3600)
    rate_limit_chat_per_window: int = Field(default=12, ge=1, le=1000)
    rate_limit_write_per_window: int = Field(default=30, ge=1, le=2000)
    rate_limit_max_keys: int = Field(default=10_000, ge=100, le=500_000)

    # Bounded in-memory conversation storage (single-process)
    conversation_ttl_seconds: int = Field(default=1800, ge=30, le=86_400)
    conversation_max_count: int = Field(default=500, ge=1, le=50_000)
    conversation_max_messages: int = Field(default=20, ge=2, le=200)

    @field_validator(
        "database_url",
        "direct_database_url",
        "test_database_url",
        "supabase_url",
        "supabase_jwks_url",
        "supabase_jwt_issuer",
        "supabase_jwt_secret",
        mode="before",
    )
    @classmethod
    def _empty_string_to_none(cls, value: str | None) -> str | None:
        if isinstance(value, str):
            stripped = value.strip()
            return stripped or None
        return value

    @field_validator("db_ssl_mode", mode="before")
    @classmethod
    def _normalize_ssl_mode(cls, value: str | None) -> str:
        if value is None:
            return ""
        return str(value).strip().lower()

    @field_validator("db_pool_mode", mode="before")
    @classmethod
    def _normalize_pool_mode(cls, value: str | None) -> str:
        if value is None:
            return "auto"
        return str(value).strip().lower()

    @property
    def should_expose_api_docs(self) -> bool:
        """Return True when interactive OpenAPI docs (/docs, /redoc, /openapi.json) are enabled."""
        if self.expose_api_docs is not None:
            return self.expose_api_docs
        return self.app_env != "production"

    @property
    def cors_origins_list(self) -> list[str]:
        """Parse comma-separated CORS origins into a clean list."""
        return [origin.strip() for origin in self.cors_allowed_origins.split(",") if origin.strip()]

    @property
    def resolved_supabase_issuer(self) -> str | None:
        """Return expected Supabase JWT issuer (`<supabase_url>/auth/v1`)."""
        if self.supabase_jwt_issuer:
            return self.supabase_jwt_issuer.rstrip("/")
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1"
        return None

    @property
    def resolved_supabase_jwks_url(self) -> str | None:
        """Return Supabase Auth JWKS endpoint URL."""
        if self.supabase_jwks_url:
            return self.supabase_jwks_url
        if self.supabase_url:
            return f"{self.supabase_url.rstrip('/')}/auth/v1/.well-known/jwks.json"
        return None

    @property
    def migration_database_url(self) -> str | None:
        """Return the preferred database URL for Alembic migrations.

        Prefers `DIRECT_DATABASE_URL` (direct or session pooler, port 5432),
        falling back to `DATABASE_URL` when unset.
        """
        return self.direct_database_url or self.database_url


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Return a cached Settings instance."""
    return Settings()


def clear_settings_cache() -> None:
    """Clear the cached Settings instance (useful in tests)."""
    get_settings.cache_clear()
