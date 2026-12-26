"""Verify database connectivity, SSL, pool mode, and server version without exposing secrets.

Usage:
    python -m scripts.verify_db
    python -m scripts.verify_db --direct
"""

from __future__ import annotations

import argparse
import json

from app.core.config import get_settings
from app.db.session import EngineConfig, check_database_health, create_db_engine


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Twiggy Genie database connectivity.")
    parser.add_argument(
        "--direct",
        action="store_true",
        help="Check DIRECT_DATABASE_URL (fallback to DATABASE_URL).",
    )
    args = parser.parse_args(argv)

    settings = get_settings()
    raw_url = settings.migration_database_url if args.direct else settings.database_url
    engine, resolved = create_db_engine(
        raw_url or "",
        config=EngineConfig(
            pool_mode=settings.db_pool_mode,
            ssl_mode=settings.db_ssl_mode,
        ),
    )
    try:
        health = check_database_health(engine)
        output = {
            **health,
            "target": resolved.masked_url,
            "driver": resolved.driver,
            "is_supabase": resolved.is_supabase,
            "pool_mode": resolved.pool_mode,
            "use_null_pool": resolved.use_null_pool,
            "ssl_mode": resolved.ssl_mode,
        }
        print(json.dumps(output, indent=2))
        return 0 if health["ok"] else 1
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
