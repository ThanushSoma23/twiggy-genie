"""Lazy SQLAlchemy 2.0 engine & session management with Supabase pooling & SSL support.

The engine is created lazily on first access so importing modules, running unit
tests on SQLite, or generating OpenAPI specs never fails when `.env` is absent.
"""

from __future__ import annotations

import logging
from collections.abc import Generator
from dataclasses import dataclass
from typing import Any

from sqlalchemy import Engine, create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker
from sqlalchemy.pool import NullPool, StaticPool

from app.core.config import Settings, get_settings
from app.db.url_utils import ResolvedDatabaseConfig, resolve_database_config

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class EngineConfig:
    """Pool and logging options for SQLAlchemy engine creation."""

    pool_mode: str = "auto"
    ssl_mode: str = ""
    pool_size: int = 5
    max_overflow: int = 5
    pool_timeout: int = 30
    pool_recycle: int = 300
    echo: bool = False


_engine: Engine | None = None
_session_factory: sessionmaker[Session] | None = None
_resolved_config: ResolvedDatabaseConfig | None = None


def _attach_sqlite_foreign_keys_pragma(engine: Engine) -> None:
    """Enforce SQLite foreign key constraints so unit tests mirror PostgreSQL FK rules."""

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection: Any, _connection_record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def create_db_engine(
    raw_url: str,
    *,
    config: EngineConfig | None = None,
) -> tuple[Engine, ResolvedDatabaseConfig]:
    """Create a configured SQLAlchemy 2.0 Engine for Supabase PG, local PG, or SQLite."""
    cfg = config or EngineConfig()
    resolved = resolve_database_config(
        raw_url,
        pool_mode_override=cfg.pool_mode,
        ssl_mode_override=cfg.ssl_mode,
    )

    kwargs: dict[str, Any] = {
        "echo": cfg.echo,
        "future": True,
        "connect_args": resolved.connect_args,
    }

    if resolved.is_sqlite:
        if resolved.url.database in (None, "", ":memory:"):
            kwargs["poolclass"] = StaticPool
        engine = create_engine(resolved.url, **kwargs)
        _attach_sqlite_foreign_keys_pragma(engine)
        return engine, resolved

    if resolved.use_null_pool:
        # Supavisor / PgBouncer transaction pooler handles pooling server-side.
        kwargs["poolclass"] = NullPool
    else:
        kwargs["pool_pre_ping"] = True
        kwargs["pool_size"] = cfg.pool_size
        kwargs["max_overflow"] = cfg.max_overflow
        kwargs["pool_timeout"] = cfg.pool_timeout
        kwargs["pool_recycle"] = cfg.pool_recycle

    engine = create_engine(resolved.url, **kwargs)
    return engine, resolved


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Return a SQLAlchemy 2.0 session factory bound to `engine`."""
    return sessionmaker(
        bind=engine,
        class_=Session,
        autoflush=False,
        autocommit=False,
        expire_on_commit=False,
    )


def _engine_config_from_settings(settings: Settings) -> EngineConfig:
    return EngineConfig(
        pool_mode=settings.db_pool_mode,
        ssl_mode=settings.db_ssl_mode,
        pool_size=settings.db_pool_size,
        max_overflow=settings.db_max_overflow,
        pool_timeout=settings.db_pool_timeout,
        pool_recycle=settings.db_pool_recycle,
        echo=settings.db_echo,
    )


def get_engine() -> Engine:
    """Return the lazily initialized global SQLAlchemy engine."""
    global _engine, _session_factory, _resolved_config
    if _engine is None:
        settings = get_settings()
        _engine, _resolved_config = create_db_engine(
            settings.database_url or "",
            config=_engine_config_from_settings(settings),
        )
        _session_factory = create_session_factory(_engine)
        logger.info(
            "Initialized database engine: url=%s backend=%s pool_mode=%s null_pool=%s ssl_mode=%s",
            _resolved_config.masked_url,
            _resolved_config.dialect,
            _resolved_config.pool_mode,
            _resolved_config.use_null_pool,
            _resolved_config.ssl_mode,
        )
    return _engine


def get_session_factory() -> sessionmaker[Session]:
    """Return the lazily initialized global session factory."""
    if _session_factory is None:
        get_engine()
    assert _session_factory is not None
    return _session_factory


def get_db() -> Generator[Session, None, None]:
    """FastAPI dependency yielding a scoped SQLAlchemy Session."""
    session = get_session_factory()()
    try:
        yield session
    finally:
        session.close()


def check_database_health(engine: Engine | None = None) -> dict[str, Any]:
    """Execute a lightweight connectivity check without exposing credentials."""
    target_engine = engine or get_engine()
    with target_engine.connect() as conn:
        result = conn.execute(text("SELECT 1")).scalar_one()
        dialect = conn.dialect.name
        version_row: str | None = None
        if dialect == "postgresql":
            version_row = conn.execute(text("SHOW server_version")).scalar_one_or_none()
        elif dialect == "sqlite":
            version_row = conn.execute(text("SELECT sqlite_version()")).scalar_one_or_none()
    return {
        "ok": result == 1,
        "dialect": dialect,
        "server_version": version_row,
    }


def reset_db_state() -> None:
    """Dispose and reset the global engine/session cache (useful in tests)."""
    global _engine, _session_factory, _resolved_config
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _session_factory = None
    _resolved_config = None
