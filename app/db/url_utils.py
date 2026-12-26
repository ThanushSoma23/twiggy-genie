"""Database URL normalization, Supabase SSL & pooler detection, and safe masking.

This module makes the database layer portable across:
1. Supabase PostgreSQL — Direct connection (`db.<ref>.supabase.co:5432`)
2. Supabase PostgreSQL — Session pooler (`*.pooler.supabase.com:5432`)
3. Supabase PostgreSQL — Transaction pooler (`*.pooler.supabase.com:6543`)
4. Local or self-hosted PostgreSQL (`localhost:5432`, etc.)
5. Isolated SQLite unit tests (`sqlite:///:memory:` or file-based SQLite)

Credentials are never logged or embedded in error messages.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.engine import URL, make_url
from sqlalchemy.exc import ArgumentError

from app.core.exceptions import DatabaseConfigurationError

_SUPABASE_HOST_SUFFIXES = (".supabase.co", ".pooler.supabase.com")
_SUPABASE_POOLER_SUFFIX = ".pooler.supabase.com"
_TRANSACTION_POOLER_PORTS = frozenset({6543})
_LOCAL_HOSTS = frozenset({"localhost", "127.0.0.1", "::1"})


@dataclass(frozen=True)
class ResolvedDatabaseConfig:
    """Normalized SQLAlchemy connection settings derived from DATABASE_URL."""

    url: URL
    dialect: str
    driver: str
    is_postgres: bool
    is_sqlite: bool
    is_supabase: bool
    is_pooler: bool
    pool_mode: str  # "transaction" | "session" | "direct" | "sqlite"
    use_null_pool: bool
    ssl_mode: str | None
    connect_args: dict[str, Any] = field(default_factory=dict)

    @property
    def masked_url(self) -> str:
        """Render URL safely with password redacted."""
        return self.url.render_as_string(hide_password=True)


def is_supabase_host(host: str | None) -> bool:
    """Return True when the hostname belongs to Supabase PostgreSQL."""
    if not host:
        return False
    lowered = host.lower()
    return any(lowered.endswith(suffix) for suffix in _SUPABASE_HOST_SUFFIXES)


def is_supabase_pooler_host(host: str | None) -> bool:
    """Return True when the hostname is Supabase's Supavisor pooler."""
    if not host:
        return False
    return host.lower().endswith(_SUPABASE_POOLER_SUFFIX)


def mask_database_url(raw_url: str | URL | None) -> str:
    """Safely mask credentials in a database URL for logs and diagnostics."""
    if raw_url is None:
        return "<unset>"
    try:
        parsed = raw_url if isinstance(raw_url, URL) else make_url(raw_url)
        return parsed.render_as_string(hide_password=True)
    except Exception:
        return "<invalid-database-url>"


def _normalize_postgres_driver(url: URL) -> URL:
    """Normalize legacy `postgres://` and bare `postgresql://` to psycopg v3."""
    drivername = url.drivername.lower()
    if drivername in ("postgres", "postgresql"):
        # Explicit drivers like postgresql+psycopg2:// or postgresql+asyncpg:// are preserved.
        return url.set(drivername="postgresql+psycopg")
    return url


def _is_asyncpg_url(url: URL) -> bool:
    return url.drivername.lower() == "postgresql+asyncpg"


def _is_psycopg3_url(url: URL) -> bool:
    return url.drivername.lower() in ("postgresql+psycopg", "postgresql")


def resolve_database_config(
    raw_url: str | None,
    *,
    pool_mode_override: str = "auto",
    ssl_mode_override: str = "",
) -> ResolvedDatabaseConfig:
    """Parse and normalize a database URL with Supabase pooling & SSL support.

    Raises:
        DatabaseConfigurationError: If `raw_url` is missing or malformed.
    """
    if not raw_url or not raw_url.strip():
        raise DatabaseConfigurationError(
            "DATABASE_URL is not set. Copy `.env.example` to `.env` and configure your "
            "Supabase PostgreSQL (or local PostgreSQL) DATABASE_URL. "
            "See docs/SUPABASE_SETUP.md for step-by-step instructions."
        )

    try:
        url = make_url(raw_url.strip())
    except ArgumentError as exc:
        raise DatabaseConfigurationError(
            "DATABASE_URL could not be parsed as a valid SQLAlchemy URL. "
            "Check that special characters in your password are URL-encoded."
        ) from exc

    backend = url.get_backend_name().lower()
    if backend in ("postgres", "postgresql"):
        url = _normalize_postgres_driver(url)
        backend = "postgresql"

    driver = url.drivername.lower()
    is_postgres = backend == "postgresql"
    is_sqlite = backend == "sqlite"

    if not (is_postgres or is_sqlite):
        raise DatabaseConfigurationError(
            f"Unsupported database backend '{backend}'. "
            "Expected PostgreSQL (or SQLite for unit tests)."
        )

    if is_sqlite:
        return ResolvedDatabaseConfig(
            url=url,
            dialect="sqlite",
            driver=driver,
            is_postgres=False,
            is_sqlite=True,
            is_supabase=False,
            is_pooler=False,
            pool_mode="sqlite",
            use_null_pool=False,
            ssl_mode=None,
            connect_args={"check_same_thread": False},
        )

    # PostgreSQL (Supabase or local/self-hosted)
    host = url.host
    port = url.port or 5432
    supabase = is_supabase_host(host)
    pooler = is_supabase_pooler_host(host) or port in _TRANSACTION_POOLER_PORTS

    normalized_pool_override = (pool_mode_override or "auto").strip().lower()
    if normalized_pool_override not in ("auto", "session", "transaction"):
        raise DatabaseConfigurationError(
            f"Invalid DB_POOL_MODE '{pool_mode_override}'. Use 'auto', 'session', or 'transaction'."
        )

    if normalized_pool_override == "transaction":
        pool_mode = "transaction"
    elif normalized_pool_override == "session":
        pool_mode = "session"
    elif port in _TRANSACTION_POOLER_PORTS or _has_pgbouncer_hint(url):
        pool_mode = "transaction"
    elif pooler:
        pool_mode = "session"
    else:
        pool_mode = "direct"

    use_null_pool = pool_mode == "transaction"

    # Strip non-driver query parameters such as `?pgbouncer=true` that psycopg/psycopg2 reject.
    query = dict(url.query)
    query.pop("pgbouncer", None)

    # Resolve SSL mode: explicit override > URL query param > Supabase auto-require.
    existing_ssl = _first_str(query.get("sslmode"))
    override_ssl = (ssl_mode_override or "").strip().lower()
    ssl_mode: str | None
    if override_ssl:
        ssl_mode = override_ssl
    elif existing_ssl:
        ssl_mode = existing_ssl.lower()
    elif supabase:
        ssl_mode = "require"
    elif host and host.lower() in _LOCAL_HOSTS:
        ssl_mode = None
    else:
        ssl_mode = None

    connect_args: dict[str, Any] = {}

    if _is_asyncpg_url(url):
        # asyncpg does not accept `sslmode` as a query parameter; translate to connect_args["ssl"].
        query.pop("sslmode", None)
        if ssl_mode in ("require", "verify-ca", "verify-full"):
            connect_args["ssl"] = ssl_mode
        elif ssl_mode == "disable":
            connect_args["ssl"] = False
        if pool_mode == "transaction":
            connect_args["statement_cache_size"] = 0
            connect_args["prepared_statement_cache_size"] = 0
    else:
        if ssl_mode:
            query["sslmode"] = ssl_mode
        if _is_psycopg3_url(url) and pool_mode == "transaction":
            # Supavisor / PgBouncer transaction mode rejects server-side prepared statements.
            # In psycopg v3, `prepare_threshold=None` completely disables automatic prepares.
            connect_args["prepare_threshold"] = None

    final_url = url.set(query=query)

    return ResolvedDatabaseConfig(
        url=final_url,
        dialect="postgresql",
        driver=driver,
        is_postgres=True,
        is_sqlite=False,
        is_supabase=supabase,
        is_pooler=pooler,
        pool_mode=pool_mode,
        use_null_pool=use_null_pool,
        ssl_mode=ssl_mode,
        connect_args=connect_args,
    )


def _first_str(value: str | tuple[str, ...] | None) -> str | None:
    if value is None:
        return None
    if isinstance(value, tuple):
        return value[0] if value else None
    return str(value)


def _has_pgbouncer_hint(url: URL) -> bool:
    hint = _first_str(url.query.get("pgbouncer"))
    return hint is not None and hint.strip().lower() in ("true", "1", "yes")
