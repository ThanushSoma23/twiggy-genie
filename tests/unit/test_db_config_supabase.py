"""Unit tests for Supabase PostgreSQL URL normalization, SSL, pooling, and portability."""

from __future__ import annotations

import pytest
from sqlalchemy.pool import NullPool, QueuePool

from app.core.exceptions import DatabaseConfigurationError
from app.core.logging import redact_secrets
from app.db.session import EngineConfig, create_db_engine
from app.db.url_utils import mask_database_url, resolve_database_config

pytestmark = pytest.mark.unit


def test_missing_database_url_raises_clear_error() -> None:
    with pytest.raises(DatabaseConfigurationError, match="DATABASE_URL is not set"):
        resolve_database_config(None)
    with pytest.raises(DatabaseConfigurationError, match="DATABASE_URL is not set"):
        resolve_database_config("   ")


def test_malformed_database_url_does_not_leak_password() -> None:
    with pytest.raises(DatabaseConfigurationError) as exc_info:
        resolve_database_config("not-a-valid-url://user:supersecret@")
    assert "supersecret" not in str(exc_info.value)


def test_supabase_transaction_pooler_uses_null_pool_disables_prepares_and_requires_ssl() -> None:
    url = "postgresql://postgres.projref:S3cr3t%40Pass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    resolved = resolve_database_config(url)

    assert resolved.dialect == "postgresql"
    assert resolved.driver == "postgresql+psycopg"
    assert resolved.is_supabase is True
    assert resolved.is_pooler is True
    assert resolved.pool_mode == "transaction"
    assert resolved.use_null_pool is True
    assert resolved.ssl_mode == "require"
    assert resolved.url.query["sslmode"] == "require"
    assert resolved.connect_args["prepare_threshold"] is None
    assert "S3cr3t" not in resolved.masked_url

    engine, _ = create_db_engine(url)
    try:
        assert isinstance(engine.pool, NullPool)
    finally:
        engine.dispose()


def test_supabase_session_pooler_uses_queue_pool_and_requires_ssl() -> None:
    url = "postgres://postgres.projref:dummy@aws-0-ap-south-1.pooler.supabase.com:5432/postgres"
    resolved = resolve_database_config(url)

    assert resolved.driver == "postgresql+psycopg"
    assert resolved.is_supabase is True
    assert resolved.is_pooler is True
    assert resolved.pool_mode == "session"
    assert resolved.use_null_pool is False
    assert resolved.ssl_mode == "require"
    assert "prepare_threshold" not in resolved.connect_args

    engine, _ = create_db_engine(url, config=EngineConfig(pool_size=4, max_overflow=2))
    try:
        assert isinstance(engine.pool, QueuePool)
        assert engine.pool.size() == 4
    finally:
        engine.dispose()


def test_supabase_direct_connection_enables_ssl_and_strips_pgbouncer_param() -> None:
    url = "postgresql://postgres:dummy@db.projref.supabase.co:5432/postgres?pgbouncer=true"
    resolved = resolve_database_config(url)

    assert resolved.is_supabase is True
    assert resolved.pool_mode == "transaction"
    assert resolved.use_null_pool is True
    assert resolved.ssl_mode == "require"
    assert "pgbouncer" not in resolved.url.query
    assert resolved.connect_args["prepare_threshold"] is None


def test_supabase_asyncpg_url_translates_ssl_and_disables_statement_cache() -> None:
    url = "postgresql+asyncpg://postgres.projref:dummy@aws-0-ap-south-1.pooler.supabase.com:6543/postgres?sslmode=require"
    resolved = resolve_database_config(url)

    assert resolved.driver == "postgresql+asyncpg"
    assert "sslmode" not in resolved.url.query
    assert resolved.connect_args["ssl"] == "require"
    assert resolved.connect_args["statement_cache_size"] == 0
    assert resolved.connect_args["prepared_statement_cache_size"] == 0


def test_local_postgres_remains_portable_without_forced_ssl() -> None:
    url = "postgresql://postgres:localpass@localhost:5432/twiggy_genie"
    resolved = resolve_database_config(url)

    assert resolved.is_postgres is True
    assert resolved.is_supabase is False
    assert resolved.is_pooler is False
    assert resolved.pool_mode == "direct"
    assert resolved.use_null_pool is False
    assert resolved.ssl_mode is None
    assert "sslmode" not in resolved.url.query


def test_ssl_mode_and_pool_mode_overrides_work() -> None:
    url = "postgresql://postgres:localpass@localhost:5432/twiggy_genie"
    resolved = resolve_database_config(
        url,
        pool_mode_override="transaction",
        ssl_mode_override="verify-full",
    )

    assert resolved.pool_mode == "transaction"
    assert resolved.use_null_pool is True
    assert resolved.ssl_mode == "verify-full"
    assert resolved.url.query["sslmode"] == "verify-full"
    assert resolved.connect_args["prepare_threshold"] is None


def test_mask_and_redact_helpers_hide_passwords() -> None:
    raw = "postgresql+psycopg://postgres.ref:VerySecret123@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    assert "VerySecret123" not in mask_database_url(raw)
    assert "VerySecret123" not in redact_secrets(f"Connecting to {raw}")
