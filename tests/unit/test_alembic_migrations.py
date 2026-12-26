"""Unit tests verifying Alembic migrations (PostgreSQL offline SQL + SQLite roundtrip)."""

from __future__ import annotations

import io
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import create_engine, inspect

pytestmark = pytest.mark.unit

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _make_alembic_config(
    *,
    db_url: str | None = None,
    stdout: io.StringIO | None = None,
) -> Config:
    cfg = Config(str(PROJECT_ROOT / "alembic.ini"), stdout=stdout)
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    if db_url is not None:
        cfg.set_main_option("sqlalchemy.url", db_url)
    return cfg


def test_alembic_offline_postgresql_sql_generation(capsys: pytest.CaptureFixture[str]) -> None:
    cfg = _make_alembic_config(
        db_url="postgresql://postgres:placeholder@db.example.supabase.co:5432/postgres?sslmode=require",
    )
    command.upgrade(cfg, "head", sql=True)
    sql_output = capsys.readouterr().out

    for table in (
        "restaurants",
        "dishes",
        "users",
        "user_dietary_profiles",
        "user_allergen_preferences",
        "carts",
        "cart_items",
        "orders",
        "order_items",
    ):
        assert f"CREATE TABLE {table}" in sql_output

    assert "JSONB" in sql_output
    assert "UUID" in sql_output
    assert "spice_level >= 0 AND spice_level <= 5" in sql_output
    assert "placeholder" not in sql_output


def test_alembic_sqlite_upgrade_downgrade_roundtrip(tmp_path: Path) -> None:
    db_file = tmp_path / "alembic_roundtrip.db"
    db_url = f"sqlite:///{db_file.as_posix()}"
    cfg = _make_alembic_config(db_url=db_url)

    command.upgrade(cfg, "head")
    engine = create_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "restaurants" in tables
        assert "dishes" in tables
        assert "orders" in tables
    finally:
        engine.dispose()

    command.downgrade(cfg, "base")
    engine = create_engine(db_url)
    try:
        tables = set(inspect(engine).get_table_names())
        assert "restaurants" not in tables
        assert "dishes" not in tables
    finally:
        engine.dispose()

    command.upgrade(cfg, "head")
