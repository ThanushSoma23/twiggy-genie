"""Idempotent dataset importer for Twiggy Genie v1 (`R001`–`R120`, `D0001`–`D3000`).

Uses canonical JSON files (`restaurants.json`, `dishes.json`) and performs
transactional `INSERT ... ON CONFLICT (id) DO UPDATE` upserts so re-running
never creates duplicates and preserves all canonical dataset IDs verbatim.

Usage:
    python -m scripts.import_dataset
    python -m scripts.import_dataset --dry-run
    python -m scripts.import_dataset --verify-only
    python -m scripts.import_dataset --dataset-dir data/twiggy_genie_v1 --use-direct-url
"""

from __future__ import annotations

import argparse
import json
import logging
import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import DatasetValidationError
from app.core.logging import configure_logging
from app.db.session import EngineConfig, create_db_engine, create_session_factory
from app.repositories.dish_repository import DishRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.dish import DishCreate
from app.schemas.restaurant import RestaurantCreate

logger = logging.getLogger(__name__)

RESTAURANT_ID_RE = re.compile(r"^R\d{3}$")
DISH_ID_RE = re.compile(r"^D\d{4}$")


@dataclass(frozen=True)
class DatasetSummary:
    restaurant_count: int
    dish_count: int
    closed_restaurant_ids: list[str]
    spice_zero_count: int
    non_standard_description_ids: list[str]
    has_r001: bool
    has_d0001: bool


def load_and_validate_dataset(
    dataset_dir: Path,
    *,
    strict_v1_counts: bool = True,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], DatasetSummary]:
    """Read, validate, and summarize canonical JSON seed files without altering data."""
    restaurants_path = dataset_dir / "restaurants.json"
    dishes_path = dataset_dir / "dishes.json"

    if not restaurants_path.is_file():
        raise DatasetValidationError(f"Missing restaurants seed file: {restaurants_path}")
    if not dishes_path.is_file():
        raise DatasetValidationError(f"Missing dishes seed file: {dishes_path}")

    raw_restaurants = json.loads(restaurants_path.read_text(encoding="utf-8"))
    raw_dishes = json.loads(dishes_path.read_text(encoding="utf-8"))

    if not isinstance(raw_restaurants, list) or not isinstance(raw_dishes, list):
        raise DatasetValidationError("restaurants.json and dishes.json must contain JSON arrays.")

    validated_restaurants: list[dict[str, Any]] = []
    seen_restaurant_ids: set[str] = set()
    non_standard_desc_ids: list[str] = []
    closed_ids: list[str] = []

    for item in raw_restaurants:
        model = RestaurantCreate.model_validate(item)
        if not RESTAURANT_ID_RE.match(model.id):
            raise DatasetValidationError(f"Unexpected restaurant ID format: {model.id!r}")
        if model.id in seen_restaurant_ids:
            raise DatasetValidationError(f"Duplicate restaurant ID in dataset: {model.id!r}")
        seen_restaurant_ids.add(model.id)

        expected_desc = f"{model.cuisine} favourites in {model.city}, cooked fresh."
        if model.description != expected_desc:
            non_standard_desc_ids.append(model.id)
        if not model.is_open:
            closed_ids.append(model.id)

        validated_restaurants.append(model.model_dump())

    validated_dishes: list[dict[str, Any]] = []
    seen_dish_ids: set[str] = set()
    dishes_per_restaurant: Counter[str] = Counter()
    spice_zero_count = 0

    for item in raw_dishes:
        dish_model = DishCreate.model_validate(item)
        if not DISH_ID_RE.match(dish_model.id):
            raise DatasetValidationError(f"Unexpected dish ID format: {dish_model.id!r}")
        if dish_model.id in seen_dish_ids:
            raise DatasetValidationError(f"Duplicate dish ID in dataset: {dish_model.id!r}")
        if dish_model.restaurant_id not in seen_restaurant_ids:
            raise DatasetValidationError(
                f"Dish {dish_model.id!r} references missing "
                f"restaurant_id {dish_model.restaurant_id!r}"
            )
        seen_dish_ids.add(dish_model.id)
        dishes_per_restaurant[dish_model.restaurant_id] += 1
        if dish_model.spice_level == 0:
            spice_zero_count += 1

        row = dish_model.model_dump()
        row["veg_type"] = dish_model.veg_type.value
        validated_dishes.append(row)

    has_r001 = "R001" in seen_restaurant_ids
    has_d0001 = "D0001" in seen_dish_ids

    if strict_v1_counts:
        if len(validated_restaurants) != 120:
            raise DatasetValidationError(
                f"Expected 120 restaurants in v1 dataset, found {len(validated_restaurants)}."
            )
        if len(validated_dishes) != 3000:
            raise DatasetValidationError(
                f"Expected 3000 dishes in v1 dataset, found {len(validated_dishes)}."
            )
        bad_counts = {rid: cnt for rid, cnt in dishes_per_restaurant.items() if cnt != 25}
        if bad_counts:
            raise DatasetValidationError(
                f"Expected 25 dishes per restaurant, mismatches found: {bad_counts}"
            )
        if not (has_r001 and has_d0001):
            raise DatasetValidationError("Canonical IDs R001 and D0001 must be present in dataset.")

    summary = DatasetSummary(
        restaurant_count=len(validated_restaurants),
        dish_count=len(validated_dishes),
        closed_restaurant_ids=sorted(closed_ids),
        spice_zero_count=spice_zero_count,
        non_standard_description_ids=sorted(non_standard_desc_ids),
        has_r001=has_r001,
        has_d0001=has_d0001,
    )
    return validated_restaurants, validated_dishes, summary


def import_dataset_into_session(
    session: Session,
    restaurants: list[dict[str, Any]],
    dishes: list[dict[str, Any]],
) -> dict[str, Any]:
    """Perform transactional, idempotent upsert of restaurants and dishes."""
    restaurant_repo = RestaurantRepository(session)
    dish_repo = DishRepository(session)

    with session.begin():
        restaurants_upserted = restaurant_repo.upsert_many(restaurants)
        dishes_upserted = dish_repo.upsert_many(dishes)
        final_restaurants = restaurant_repo.count()
        final_dishes = dish_repo.count()
        r001 = restaurant_repo.get_by_id("R001")
        d0001 = dish_repo.get_by_id("D0001")
        r001_name = r001.name if r001 else None
        d0001_name = d0001.name if d0001 else None

    return {
        "restaurants_upserted": restaurants_upserted,
        "dishes_upserted": dishes_upserted,
        "final_restaurant_count": final_restaurants,
        "final_dish_count": final_dishes,
        "r001_name": r001_name,
        "d0001_name": d0001_name,
    }


def verify_database_dataset(session: Session) -> dict[str, Any]:
    """Verify canonical counts and sentinel IDs already stored in the database."""
    restaurant_repo = RestaurantRepository(session)
    dish_repo = DishRepository(session)
    r_count = restaurant_repo.count()
    d_count = dish_repo.count()
    r001 = restaurant_repo.get_by_id("R001")
    d0001 = dish_repo.get_by_id("D0001")
    return {
        "restaurant_count": r_count,
        "dish_count": d_count,
        "r001_exists": r001 is not None,
        "d0001_exists": d0001 is not None,
        "r001_name": r001.name if r001 else None,
        "d0001_name": d0001.name if d0001 else None,
    }


def build_arg_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description=(
            "Idempotently import Twiggy Genie v1 JSON dataset into PostgreSQL "
            "(Supabase or local)."
        )
    )
    parser.add_argument(
        "--dataset-dir",
        type=Path,
        default=None,
        help="Directory with restaurants.json and dishes.json (defaults to DATASET_DIR in .env).",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Validate dataset JSON files only; do not connect to or write the database.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Check existing database counts and R001/D0001 presence without writing.",
    )
    parser.add_argument(
        "--use-direct-url",
        action="store_true",
        help="Prefer DIRECT_DATABASE_URL (port 5432) over DATABASE_URL (for Supabase poolers).",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    settings = get_settings()
    configure_logging(settings.log_level)
    args = build_arg_parser().parse_args(argv)

    dataset_dir = args.dataset_dir or settings.dataset_dir

    if args.verify_only:
        raw_url = settings.migration_database_url if args.use_direct_url else settings.database_url
        engine, resolved = create_db_engine(
            raw_url or "",
            config=EngineConfig(
                pool_mode=settings.db_pool_mode,
                ssl_mode=settings.db_ssl_mode,
                echo=settings.db_echo,
            ),
        )
        try:
            session_factory = create_session_factory(engine)
            with session_factory() as session:
                result = verify_database_dataset(session)
            logger.info("Database verification (%s): %s", resolved.masked_url, result)
            print(json.dumps(result, indent=2))
            ok = (
                result["restaurant_count"] == 120
                and result["dish_count"] == 3000
                and result["r001_exists"]
                and result["d0001_exists"]
            )
            return 0 if ok else 1
        finally:
            engine.dispose()

    restaurants, dishes, summary = load_and_validate_dataset(dataset_dir)
    logger.info(
        "Validated dataset at %s: %d restaurants, %d dishes, %d closed, %d with spice_level=0",
        dataset_dir,
        summary.restaurant_count,
        summary.dish_count,
        len(summary.closed_restaurant_ids),
        summary.spice_zero_count,
    )
    if summary.non_standard_description_ids:
        logger.warning(
            "Preserving %d non-standard restaurant description(s) verbatim as untrusted data: %s",
            len(summary.non_standard_description_ids),
            ", ".join(summary.non_standard_description_ids),
        )

    if args.dry_run:
        print(
            json.dumps(
                {
                    "mode": "dry-run",
                    "restaurant_count": summary.restaurant_count,
                    "dish_count": summary.dish_count,
                    "closed_restaurant_ids": summary.closed_restaurant_ids,
                    "spice_zero_count": summary.spice_zero_count,
                    "non_standard_description_ids": summary.non_standard_description_ids,
                    "has_r001": summary.has_r001,
                    "has_d0001": summary.has_d0001,
                },
                indent=2,
            )
        )
        return 0

    raw_url = settings.migration_database_url if args.use_direct_url else settings.database_url
    engine, resolved = create_db_engine(
        raw_url or "",
        config=EngineConfig(
            pool_mode=settings.db_pool_mode,
            ssl_mode=settings.db_ssl_mode,
            echo=settings.db_echo,
        ),
    )
    try:
        logger.info(
            "Importing dataset into %s (pool_mode=%s, null_pool=%s, ssl_mode=%s)",
            resolved.masked_url,
            resolved.pool_mode,
            resolved.use_null_pool,
            resolved.ssl_mode,
        )
        session_factory = create_session_factory(engine)
        with session_factory() as session:
            report = import_dataset_into_session(session, restaurants, dishes)
        print(json.dumps(report, indent=2))
        return 0
    finally:
        engine.dispose()


if __name__ == "__main__":
    raise SystemExit(main())
