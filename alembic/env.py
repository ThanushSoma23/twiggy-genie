"""Alembic migration environment configured for Supabase PostgreSQL & portability.

URL resolution priority:
1. Alembic config option `sqlalchemy.url` (only if explicitly overridden in tests/CLI)
2. `DIRECT_DATABASE_URL` from environment / `.env` (recommended for Supabase migrations)
3. `DATABASE_URL` from environment / `.env`

No database credentials are hardcoded anywhere in this file.
"""

from __future__ import annotations

import logging
from logging.config import fileConfig

from alembic import context
from sqlalchemy.pool import NullPool

import app.models  # noqa: F401  -- registers all ORM tables on Base.metadata
from app.core.config import get_settings
from app.core.logging import SecretRedactingFilter
from app.db.base import Base
from app.db.session import EngineConfig, create_db_engine
from app.db.url_utils import resolve_database_config

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

logger = logging.getLogger("alembic.env")
for handler in logging.getLogger().handlers:
    handler.addFilter(SecretRedactingFilter())

target_metadata = Base.metadata


def _get_raw_database_url() -> str | None:
    explicit_url = config.get_main_option("sqlalchemy.url")
    if explicit_url and explicit_url.strip():
        return explicit_url.strip()
    settings = get_settings()
    return settings.migration_database_url


def run_migrations_offline() -> None:
    """Run migrations in 'offline' mode to emit SQL without a live DB connection."""
    x_args = context.get_x_argument(as_dictionary=True)
    raw_url = _get_raw_database_url()
    dialect_override = x_args.get("dialect")

    if raw_url:
        settings = get_settings()
        resolved = resolve_database_config(
            raw_url,
            pool_mode_override=settings.db_pool_mode,
            ssl_mode_override=settings.db_ssl_mode,
        )
        context.configure(
            url=resolved.url.render_as_string(hide_password=True),
            target_metadata=target_metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            compare_type=True,
            compare_server_default=True,
        )
    elif dialect_override:
        context.configure(
            dialect_name=dialect_override,
            target_metadata=target_metadata,
            literal_binds=True,
            dialect_opts={"paramstyle": "named"},
            compare_type=True,
            compare_server_default=True,
        )
    else:
        raise RuntimeError(
            "No database URL configured for offline migration. Set DATABASE_URL / "
            "DIRECT_DATABASE_URL in `.env`, or pass `-x dialect=postgresql`."
        )

    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    """Run migrations in 'online' mode against Supabase PG, local PG, or SQLite."""
    raw_url = _get_raw_database_url()
    settings = get_settings()

    # Always prefer NullPool for short-lived migration runs.
    resolved = resolve_database_config(
        raw_url,
        pool_mode_override=settings.db_pool_mode,
        ssl_mode_override=settings.db_ssl_mode,
    )

    if resolved.is_supabase and resolved.pool_mode == "transaction":
        logger.warning(
            "Running Alembic via Supabase Transaction Pooler (port 6543). "
            "Prepared statements are disabled, but setting DIRECT_DATABASE_URL "
            "(Session Pooler or Direct connection on port 5432) is strongly recommended "
            "for DDL migrations."
        )

    logger.info(
        "Running Alembic migrations: target=%s dialect=%s pool_mode=%s ssl_mode=%s",
        resolved.masked_url,
        resolved.dialect,
        resolved.pool_mode,
        resolved.ssl_mode,
    )

    engine, _ = create_db_engine(
        raw_url or "",
        config=EngineConfig(
            pool_mode=settings.db_pool_mode,
            ssl_mode=settings.db_ssl_mode,
            echo=settings.db_echo,
        ),
    )

    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                compare_type=True,
                compare_server_default=True,
                render_as_batch=connection.dialect.name == "sqlite",
                poolclass=NullPool,
            )
            with context.begin_transaction():
                context.run_migrations()
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
