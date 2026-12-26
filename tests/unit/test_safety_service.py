"""Unit tests for deterministic dietary and allergen safety validation."""

from __future__ import annotations

import pytest

from app.core.exceptions import SafetyViolationError, ValidationError
from app.core.security import DIETARY_SAFETY_DISCLAIMER
from app.models.dish import Dish
from app.services.safety_service import KNOWN_ALLERGENS, SafetyService

pytestmark = pytest.mark.unit


def _make_dish(
    dish_id: str,
    *,
    name: str = "Test Dish",
    veg_type: str = "veg",
    jain_friendly: bool = False,
    allergens: list[str] | None = None,
    price: int = 200,
    rating: float = 4.2,
) -> Dish:
    return Dish(
        id=dish_id,
        restaurant_id="R001",
        name=name,
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        spice_level=2,
        allergens=[] if allergens is None else allergens,
        price=price,
        prep_minutes=15,
        rating=rating,
    )


def test_vegetarian_blocks_egg_and_nonveg() -> None:
    svc = SafetyService()
    veg = _make_dish("D1", veg_type="veg")
    egg = _make_dish("D2", veg_type="egg")
    nonveg = _make_dish("D3", veg_type="nonveg")

    assert svc.check_dietary_constraints(veg, "veg").allowed is True
    assert svc.check_dietary_constraints(egg, "veg").allowed is False
    assert svc.check_dietary_constraints(nonveg, "veg").allowed is False
    assert svc.check_dietary_constraints(nonveg, "veg").disclaimer == DIETARY_SAFETY_DISCLAIMER


def test_egg_diet_allows_veg_and_egg_blocks_nonveg() -> None:
    svc = SafetyService()
    assert svc.check_dietary_constraints(_make_dish("D1", veg_type="veg"), "egg").allowed is True
    assert svc.check_dietary_constraints(_make_dish("D2", veg_type="egg"), "egg").allowed is True
    assert (
        svc.check_dietary_constraints(_make_dish("D3", veg_type="nonveg"), "egg").allowed is False
    )


def test_jain_requires_veg_and_jain_friendly_true() -> None:
    svc = SafetyService()
    jain_ok = _make_dish("D1", veg_type="veg", jain_friendly=True)
    veg_non_jain = _make_dish("D2", veg_type="veg", jain_friendly=False)
    egg_marked_jain = _make_dish("D3", veg_type="egg", jain_friendly=True)
    nonveg_marked_jain = _make_dish("D4", veg_type="nonveg", jain_friendly=True)

    assert svc.check_dietary_constraints(jain_ok, "jain").allowed is True
    assert svc.check_dietary_constraints(veg_non_jain, "jain").allowed is False
    assert svc.check_dietary_constraints(egg_marked_jain, "jain").allowed is False
    assert svc.check_dietary_constraints(nonveg_marked_jain, "jain").allowed is False


@pytest.mark.parametrize("allergen", sorted(KNOWN_ALLERGENS))
def test_all_seven_allergens_blocked_case_insensitively(allergen: str) -> None:
    svc = SafetyService()
    unsafe_dish = _make_dish("D1", allergens=[allergen.upper()])
    safe_dish = _make_dish("D2", allergens=[])

    blocked = svc.check_allergens(unsafe_dish, [allergen])
    assert blocked.allowed is False
    assert blocked.allergen_ok is False
    assert blocked.conflicting_allergens == [allergen]
    assert "cross-contamination" in blocked.disclaimer.lower()

    assert svc.check_allergens(safe_dish, [allergen]).allowed is True

    with pytest.raises(SafetyViolationError) as exc_info:
        svc.assert_dish_safe(unsafe_dish, excluded_allergens=[allergen])
    assert exc_info.value.code == "allergen_conflict"


def test_egg_allergen_checked_independently_of_veg_type() -> None:
    svc = SafetyService()
    veg_with_egg_allergen = _make_dish("D1", veg_type="veg", allergens=["egg"])
    result = svc.evaluate_dish(veg_with_egg_allergen, diet_type="veg", excluded_allergens=["egg"])

    assert result.diet_ok is True
    assert result.allergen_ok is False
    assert result.allowed is False
    assert result.conflicting_allergens == ["egg"]


def test_incomplete_allergen_metadata_fails_closed_when_exclusions_requested() -> None:
    svc = SafetyService()
    dish = _make_dish("D1")
    dish.allergens = None  # type: ignore[assignment]

    res = svc.check_allergens(dish, ["peanut"])
    assert res.allowed is False
    assert res.metadata_incomplete is True


def test_invalid_diet_type_fails_closed() -> None:
    svc = SafetyService()
    with pytest.raises(ValidationError, match="Unsupported diet type"):
        svc.check_dietary_constraints(_make_dish("D1"), "carnivore")


def test_filter_and_suggest_alternatives() -> None:
    svc = SafetyService()
    dishes = [
        _make_dish("D1", veg_type="nonveg", allergens=["peanut"], rating=4.9),
        _make_dish("D2", veg_type="veg", jain_friendly=True, allergens=[], price=250, rating=4.4),
        _make_dish("D3", veg_type="veg", jain_friendly=True, allergens=["dairy"], rating=4.8),
        _make_dish("D4", veg_type="veg", jain_friendly=True, allergens=[], price=180, rating=4.4),
    ]
    safe, rejected = svc.filter_safe_dishes(dishes, diet_type="jain", excluded_allergens=["dairy"])
    assert [d.id for d in safe] == ["D2", "D4"]
    assert set(rejected.keys()) == {"D1", "D3"}

    alts = svc.suggest_alternatives(dishes, diet_type="jain", excluded_allergens=["dairy"], limit=1)
    assert [d.id for d in alts] == ["D4"]  # same rating, lower price
