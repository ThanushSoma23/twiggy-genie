"""Shared pytest fixtures.

IMPORTANT:
- `sqlite_session` uses SQLite in-memory ONLY for compatible isolated unit tests.
- Real PostgreSQL integration tests live in `tests/integration/` and require
  `TEST_DATABASE_URL` (Supabase PostgreSQL or local PostgreSQL).
"""

from __future__ import annotations

from collections.abc import Generator
from pathlib import Path

import pytest
from sqlalchemy import Engine
from sqlalchemy.orm import Session

import app.models  # noqa: F401
from app.db.base import Base
from app.db.session import create_db_engine, create_session_factory

PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATASET_DIR = PROJECT_ROOT / "data" / "twiggy_genie_v1"


@pytest.fixture()
def sqlite_engine() -> Generator[Engine, None, None]:
    """Isolated in-memory SQLite engine with foreign keys enforced (unit tests only)."""
    engine, _ = create_db_engine("sqlite:///:memory:")
    Base.metadata.create_all(engine)
    try:
        yield engine
    finally:
        Base.metadata.drop_all(engine)
        engine.dispose()


@pytest.fixture()
def sqlite_session(sqlite_engine: Engine) -> Generator[Session, None, None]:
    """Isolated SQLAlchemy session bound to the in-memory SQLite engine."""
    factory = create_session_factory(sqlite_engine)
    session = factory()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture(scope="session")
def dataset_dir() -> Path:
    return DATASET_DIR
