"""Deterministic dietary and allergen safety validation service.

All dietary and allergen checks are enforced server-side against structured
dataset attributes (`veg_type`, `jain_friendly`, `allergens`). This module
never trusts restaurant descriptions or LLM assertions, and never claims medical
safety or cross-contamination guarantees.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from app.core.exceptions import SafetyViolationError, ValidationError
from app.core.security import DIETARY_SAFETY_DISCLAIMER
from app.models.dish import Dish
from app.schemas.common import DietType

KNOWN_ALLERGENS: frozenset[str] = frozenset(
    {"dairy", "egg", "gluten", "peanut", "shellfish", "soy", "tree_nut"}
)
VALID_DIET_TYPES: frozenset[str] = frozenset({item.value for item in DietType})


@dataclass(frozen=True)
class SafetyCheckResult:
    """Structured outcome of a deterministic dietary and/or allergen check."""

    dish_id: str
    dish_name: str
    allowed: bool
    diet_ok: bool
    allergen_ok: bool
    violations: list[str] = field(default_factory=list)
    conflicting_allergens: list[str] = field(default_factory=list)
    declared_allergens: list[str] = field(default_factory=list)
    metadata_incomplete: bool = False
    disclaimer: str = DIETARY_SAFETY_DISCLAIMER


def normalize_diet_type(diet_type: DietType | str | None) -> str | None:
    """Validate and normalize a dietary constraint value."""
    if diet_type is None:
        return None
    raw = diet_type.value if isinstance(diet_type, DietType) else str(diet_type)
    normalized = raw.strip().lower()
    if not normalized:
        return None
    if normalized not in VALID_DIET_TYPES:
        allowed = ", ".join(sorted(VALID_DIET_TYPES))
        raise ValidationError(
            f"Unsupported diet type '{diet_type}'. Allowed values: {allowed}."
        )
    return normalized


def normalize_allergens(allergens: Sequence[str] | None) -> list[str]:
    """Normalize allergen strings to lowercase, trimmed, deduplicated, sorted values."""
    if not allergens:
        return []
    return sorted({str(item).strip().lower() for item in allergens if str(item).strip()})


class SafetyService:
    """Deterministic backend safety checks shared by REST, MCP, and agent layers."""

    def __init__(self, *, disclaimer: str = DIETARY_SAFETY_DISCLAIMER) -> None:
        self.disclaimer = disclaimer

    def check_dietary_constraints(
        self,
        dish: Dish,
        diet_type: DietType | str,
    ) -> SafetyCheckResult:
        """Validate a dish against vegetarian, egg, Jain, or non-vegetarian rules."""
        normalized_diet = normalize_diet_type(diet_type)
        if normalized_diet is None:
            raise ValidationError("diet_type is required for dietary validation.")

        veg_type = (dish.veg_type or "").strip().lower()
        violations: list[str] = []
        diet_ok = True

        if normalized_diet == DietType.VEG.value:
            if veg_type != "veg":
                diet_ok = False
                violations.append(
                    f"Dish '{dish.name}' ({dish.id}) is '{veg_type}', not vegetarian."
                )
        elif normalized_diet == DietType.EGG.value:
            if veg_type not in ("veg", "egg"):
                diet_ok = False
                violations.append(
                    f"Dish '{dish.name}' ({dish.id}) is '{veg_type}', "
                    "not allowed for an egg diet."
                )
        elif normalized_diet == DietType.JAIN.value:
            if veg_type != "veg" or not bool(dish.jain_friendly):
                diet_ok = False
                violations.append(
                    f"Dish '{dish.name}' ({dish.id}) is not Jain-friendly "
                    f"(veg_type='{veg_type}', jain_friendly={bool(dish.jain_friendly)})."
                )
        elif normalized_diet == DietType.NONVEG.value:
            diet_ok = True

        declared = normalize_allergens(dish.allergens)
        return SafetyCheckResult(
            dish_id=dish.id,
            dish_name=dish.name,
            allowed=diet_ok,
            diet_ok=diet_ok,
            allergen_ok=True,
            violations=violations,
            declared_allergens=declared,
            disclaimer=self.disclaimer,
        )

    def check_allergens(
        self,
        dish: Dish,
        excluded_allergens: Sequence[str] | None,
    ) -> SafetyCheckResult:
        """Validate a dish directly against its declared `allergens` field.

        Never relies solely on `veg_type` because dishes may declare allergens
        such as `egg` independently of `veg_type`.
        """
        exclusions = normalize_allergens(excluded_allergens)
        metadata_incomplete = dish.allergens is None
        declared = normalize_allergens(dish.allergens) if dish.allergens is not None else []
        violations: list[str] = []
        conflicts: list[str] = []

        if metadata_incomplete and exclusions:
            violations.append(
                f"Dish '{dish.name}' ({dish.id}) has incomplete allergen metadata; "
                "cannot verify it is safe."
            )
            return SafetyCheckResult(
                dish_id=dish.id,
                dish_name=dish.name,
                allowed=False,
                diet_ok=True,
                allergen_ok=False,
                violations=violations,
                conflicting_allergens=[],
                declared_allergens=[],
                metadata_incomplete=True,
                disclaimer=self.disclaimer,
            )

        if exclusions:
            declared_set = set(declared)
            conflicts = sorted(declared_set.intersection(exclusions))
            if conflicts:
                violations.append(
                    f"Dish '{dish.name}' ({dish.id}) declares excluded allergen(s): "
                    f"{', '.join(conflicts)}."
                )

        allergen_ok = not conflicts and not (metadata_incomplete and bool(exclusions))
        return SafetyCheckResult(
            dish_id=dish.id,
            dish_name=dish.name,
            allowed=allergen_ok,
            diet_ok=True,
            allergen_ok=allergen_ok,
            violations=violations,
            conflicting_allergens=conflicts,
            declared_allergens=declared,
            metadata_incomplete=metadata_incomplete,
            disclaimer=self.disclaimer,
        )

    def evaluate_dish(
        self,
        dish: Dish,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
    ) -> SafetyCheckResult:
        """Run both dietary and allergen checks against a dish."""
        diet_result: SafetyCheckResult | None = None
        if normalize_diet_type(diet_type) is not None:
            diet_result = self.check_dietary_constraints(dish, diet_type or "")

        allergen_result = self.check_allergens(dish, excluded_allergens)

        diet_ok = diet_result.diet_ok if diet_result is not None else True
        allergen_ok = allergen_result.allergen_ok
        violations = (
            (diet_result.violations if diet_result is not None else [])
            + allergen_result.violations
        )

        return SafetyCheckResult(
            dish_id=dish.id,
            dish_name=dish.name,
            allowed=diet_ok and allergen_ok,
            diet_ok=diet_ok,
            allergen_ok=allergen_ok,
            violations=violations,
            conflicting_allergens=allergen_result.conflicting_allergens,
            declared_allergens=allergen_result.declared_allergens,
            metadata_incomplete=allergen_result.metadata_incomplete,
            disclaimer=self.disclaimer,
        )

    def assert_dish_safe(
        self,
        dish: Dish,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
    ) -> SafetyCheckResult:
        """Raise SafetyViolationError when a dish fails dietary or allergen rules."""
        result = self.evaluate_dish(
            dish,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )
        if not result.allowed:
            code = "allergen_conflict" if not result.allergen_ok else "dietary_violation"
            raise SafetyViolationError(
                f"{' '.join(result.violations)} ({self.disclaimer})",
                code=code,
            )
        return result

    def filter_safe_dishes(
        self,
        dishes: Sequence[Dish],
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
    ) -> tuple[list[Dish], dict[str, list[str]]]:
        """Partition dishes into safe items and a map of rejected dish IDs to reasons."""
        safe: list[Dish] = []
        rejected: dict[str, list[str]] = {}
        for dish in dishes:
            result = self.evaluate_dish(
                dish,
                diet_type=diet_type,
                excluded_allergens=excluded_allergens,
            )
            if result.allowed:
                safe.append(dish)
            else:
                rejected[dish.id] = result.violations
        return safe, rejected

    def suggest_alternatives(
        self,
        dishes: Sequence[Dish],
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        limit: int = 5,
    ) -> list[Dish]:
        """Return safe alternative dishes ordered by rating desc, price asc."""
        safe, _ = self.filter_safe_dishes(
            dishes,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )
        safe.sort(key=lambda d: (-d.rating, d.price, d.id))
        return safe[: max(0, limit)]
