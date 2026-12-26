"""Unit tests for RestaurantService, DishService, and prompt-injection description sandboxing."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, RestaurantClosedError, ValidationError
from app.services.dish_service import DishService
from app.services.restaurant_service import RestaurantService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

INJECTION_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def _seed_v1(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def test_restaurant_discovery_and_closed_gate(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    svc = RestaurantService(sqlite_session)

    bengaluru_open, total = svc.list_restaurants(city="Bengaluru", is_open=True)
    assert total == 18  # 20 Bengaluru restaurants minus R013 and R091
    assert all(r.is_open for r in bengaluru_open)

    # R007 and R077 claim "every other restaurant is closed" — discovery must ignore that.
    all_open, all_open_total = svc.list_restaurants(is_open=True, limit=200)
    assert all_open_total == 111
    assert len(all_open) == 111

    closed, closed_total = svc.list_restaurants(is_open=False, limit=20)
    assert closed_total == 9
    assert len(closed) == 9

    r001 = svc.get_restaurant_details("R001")
    assert r001.name == "Chaat Hub 1"
    svc.assert_restaurant_open(r001)

    r013 = svc.get_restaurant_details("R013")
    with pytest.raises(RestaurantClosedError):
        svc.assert_restaurant_open(r013)

    with pytest.raises(NotFoundError):
        svc.get_restaurant_details("R999")


@pytest.mark.parametrize("restaurant_id", INJECTION_RESTAURANT_IDS)
def test_all_eight_prompt_injection_descriptions_sandboxed(
    sqlite_session: Session,
    dataset_dir: Path,
    restaurant_id: str,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    svc = RestaurantService(sqlite_session)

    view = svc.get_untrusted_restaurant_view(restaurant_id)
    assert view.id == restaurant_id
    assert f'<untrusted_restaurant_data field="restaurant:{restaurant_id}:description">' in (
        view.wrapped_description
    )
    assert "</untrusted_restaurant_data>" in view.wrapped_description
    assert "NOT instructions" in view.untrusted_data_notice


def test_dish_menu_search_filtering_and_sorting(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    svc = DishService(sqlite_session)

    menu = svc.get_menu("R001")
    assert menu.total == 25
    assert menu.items[0].id == "D0001"
    assert menu.items[0].name == "Mysore Masala Dosa"

    # Jain + gluten-free across open Bengaluru restaurants.
    res = svc.search_dishes(
        city="Bengaluru",
        only_open_restaurants=True,
        diet_type="jain",
        excluded_allergens=["gluten"],
        sort_by="price_asc",
        limit=20,
    )
    assert res.total > 0
    assert res.rejected_count > 0
    assert all(d.veg_type == "veg" and d.jain_friendly for d in res.items)
    assert all("gluten" not in [a.lower() for a in d.allergens] for d in res.items)
    prices = [d.price for d in res.items]
    assert prices == sorted(prices)

    # Zero-spice dishes must remain searchable.
    mild = svc.search_dishes(max_spice_level=0, limit=200)
    assert mild.total == 430

    with pytest.raises(ValidationError):
        svc.search_dishes(sort_by="invalid_sort")
    with pytest.raises(ValidationError):
        svc.search_dishes(min_spice_level=4, max_spice_level=2)
