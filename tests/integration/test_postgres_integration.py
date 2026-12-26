"""Live PostgreSQL integration tests (Supabase or local PostgreSQL).

These tests are intentionally skipped when `TEST_DATABASE_URL` is not set.
SQLite unit tests NEVER substitute for these PostgreSQL integration checks.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from sqlalchemy import inspect

from app.db.session import create_db_engine, create_session_factory
from app.db.url_utils import resolve_database_config
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

PROJECT_ROOT = Path(__file__).resolve().parents[2]
TEST_DB_URL = os.getenv("TEST_DATABASE_URL", "").strip()

pytestmark = [
    pytest.mark.integration,
    pytest.mark.skipif(
        not TEST_DB_URL,
        reason="TEST_DATABASE_URL not configured; skipping live PostgreSQL integration tests.",
    ),
]


def test_postgres_migration_and_idempotent_import(dataset_dir: Path) -> None:
    resolved = resolve_database_config(TEST_DB_URL)
    assert resolved.is_postgres, "TEST_DATABASE_URL must point to PostgreSQL (not SQLite)."

    cfg = Config(str(PROJECT_ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(PROJECT_ROOT / "alembic"))
    cfg.set_main_option("sqlalchemy.url", TEST_DB_URL)
    command.upgrade(cfg, "head")

    engine, _ = create_db_engine(TEST_DB_URL)
    try:
        inspector = inspect(engine)
        dish_cols = {col["name"]: col for col in inspector.get_columns("dishes")}
        assert "JSONB" in str(dish_cols["allergens"]["type"]).upper()

        restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
        factory = create_session_factory(engine)
        with factory() as session:
            first = import_dataset_into_session(session, restaurants, dishes)
            second = import_dataset_into_session(session, restaurants, dishes)

        assert first["final_restaurant_count"] == 120
        assert first["final_dish_count"] == 3000
        assert second["final_restaurant_count"] == 120
        assert second["final_dish_count"] == 3000
        assert second["r001_name"] == "Chaat Hub 1"
        assert second["d0001_name"] == "Mysore Masala Dosa"
    finally:
        engine.dispose()
