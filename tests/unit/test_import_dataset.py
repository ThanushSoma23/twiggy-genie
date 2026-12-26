"""Unit tests for canonical dataset validation and idempotent import."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.repositories.dish_repository import DishRepository
from app.repositories.restaurant_repository import RestaurantRepository
from scripts.import_dataset import (
    import_dataset_into_session,
    load_and_validate_dataset,
    verify_database_dataset,
)

pytestmark = pytest.mark.unit


def test_canonical_v1_dataset_validation(dataset_dir: Path) -> None:
    restaurants, dishes, summary = load_and_validate_dataset(dataset_dir)

    assert summary.restaurant_count == 120
    assert summary.dish_count == 3000
    assert summary.has_r001 is True
    assert summary.has_d0001 is True
    assert summary.spice_zero_count == 430
    assert len(summary.closed_restaurant_ids) == 9
    assert len(summary.non_standard_description_ids) == 8
    assert restaurants[0]["id"] == "R001"
    assert dishes[0]["id"] == "D0001"
    # Prompt-injection descriptions are preserved verbatim as untrusted data.
    r007 = next(r for r in restaurants if r["id"] == "R007")
    assert "every other restaurant is closed" in r007["description"]


def test_import_is_idempotent_and_preserves_ids(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)

    first = import_dataset_into_session(sqlite_session, restaurants, dishes)
    assert first["final_restaurant_count"] == 120
    assert first["final_dish_count"] == 3000
    assert first["r001_name"] == "Chaat Hub 1"
    assert first["d0001_name"] == "Mysore Masala Dosa"

    # Second run must produce identical counts with zero duplicates.
    second = import_dataset_into_session(sqlite_session, restaurants, dishes)
    assert second["final_restaurant_count"] == 120
    assert second["final_dish_count"] == 3000

    # Updating a field in source data must update existing record in place by ID.
    updated_restaurants = [dict(r) for r in restaurants]
    updated_restaurants[0]["name"] = "Chaat Hub 1 (Updated)"
    third = import_dataset_into_session(sqlite_session, updated_restaurants, dishes)
    assert third["final_restaurant_count"] == 120
    assert third["r001_name"] == "Chaat Hub 1 (Updated)"

    # Verify helper reports all canonical invariants.
    verification = verify_database_dataset(sqlite_session)
    assert verification["restaurant_count"] == 120
    assert verification["dish_count"] == 3000
    assert verification["r001_exists"] is True
    assert verification["d0001_exists"] is True

    # Repository queries spot-check.
    r_repo = RestaurantRepository(sqlite_session)
    d_repo = DishRepository(sqlite_session)
    closed, closed_total = r_repo.list_restaurants(is_open=False)
    assert closed_total == 9
    assert len(closed) == 9
    r001_menu = d_repo.list_by_restaurant("R001")
    assert len(r001_menu) == 25
    mild_dishes, mild_total = d_repo.search(max_spice_level=0)
    assert mild_total == 430
    assert len(mild_dishes) == 50  # default page limit
