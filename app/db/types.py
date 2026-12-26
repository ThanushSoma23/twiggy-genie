"""Portable SQLAlchemy 2.0 column types across PostgreSQL and SQLite."""

from __future__ import annotations

from sqlalchemy import JSON
from sqlalchemy.dialects import postgresql

# Uses native JSONB on PostgreSQL (Supabase or local) and falls back to JSON on SQLite unit tests.
JSONType = JSON().with_variant(postgresql.JSONB(), "postgresql")
