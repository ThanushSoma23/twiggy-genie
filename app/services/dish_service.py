"""Dish menu retrieval, search, sorting, and deterministic safety filtering service."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.dish import Dish
from app.repositories.dish_repository import DishRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.common import DietType, VegType
from app.services.safety_service import SafetyService

VALID_SORT_OPTIONS: frozenset[str] = frozenset(
    {"rating", "price_asc", "price_desc", "prep_time", "name", "id"}
)


@dataclass(frozen=True)
class DishSearchResult:
    """Result envelope returned by menu and search operations."""

    items: list[Dish]
    total: int
    rejected_count: int
    safety_disclaimer: str


class DishService:
    """Domain service for dish lookup, menu retrieval, search, filtering, and sorting."""

    def __init__(
        self,
        session: Session,
        *,
        safety_service: SafetyService | None = None,
    ) -> None:
        self.dish_repo = DishRepository(session)
        self.restaurant_repo = RestaurantRepository(session)
        self.safety_service = safety_service or SafetyService()

    def get_dish(self, dish_id: str) -> Dish:
        """Fetch a dish by canonical ID (e.g. `D0001`) or raise NotFoundError."""
        cleaned = dish_id.strip()
        dish = self.dish_repo.get_by_id(cleaned)
        if dish is None:
            raise NotFoundError(f"Dish '{cleaned}' was not found.")
        return dish

    def get_menu(
        self,
        restaurant_id: str,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        only_available: bool = True,
        sort_by: str = "id",
    ) -> DishSearchResult:
        """Retrieve a restaurant's menu with optional deterministic safety filtering."""
        if sort_by not in VALID_SORT_OPTIONS:
            raise ValidationError(
                f"Invalid sort_by '{sort_by}'. Allowed: {', '.join(sorted(VALID_SORT_OPTIONS))}."
            )
        cleaned_id = restaurant_id.strip()
        restaurant = self.restaurant_repo.get_by_id(cleaned_id)
        if restaurant is None:
            raise NotFoundError(f"Restaurant '{cleaned_id}' was not found.")

        raw_dishes = list(
            self.dish_repo.list_by_restaurant(cleaned_id, only_available=only_available)
        )
        safe_dishes, rejected = self.safety_service.filter_safe_dishes(
            raw_dishes,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )
        sorted_dishes = _sort_dishes(safe_dishes, sort_by)
        return DishSearchResult(
            items=sorted_dishes,
            total=len(sorted_dishes),
            rejected_count=len(rejected),
            safety_disclaimer=self.safety_service.disclaimer,
        )

    def search_dishes(
        self,
        *,
        restaurant_id: str | None = None,
        city: str | None = None,
        only_open_restaurants: bool = False,
        veg_type: VegType | str | None = None,
        jain_friendly: bool | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        min_spice_level: int | None = None,
        max_spice_level: int | None = None,
        max_price: int | None = None,
        max_prep_minutes: int | None = None,
        query: str | None = None,
        only_available: bool = True,
        sort_by: str = "rating",
        limit: int = 50,
        offset: int = 0,
    ) -> DishSearchResult:
        """Search dishes with SQL filtering, deterministic safety enforcement, and sorting."""
        if sort_by not in VALID_SORT_OPTIONS:
            raise ValidationError(
                f"Invalid sort_by '{sort_by}'. Allowed: {', '.join(sorted(VALID_SORT_OPTIONS))}."
            )
        if limit < 1 or limit > 200:
            raise ValidationError("limit must be between 1 and 200.")
        if offset < 0:
            raise ValidationError("offset cannot be negative.")
        if min_spice_level is not None and not (0 <= min_spice_level <= 5):
            raise ValidationError("min_spice_level must be between 0 and 5.")
        if max_spice_level is not None and not (0 <= max_spice_level <= 5):
            raise ValidationError("max_spice_level must be between 0 and 5.")
        if (
            min_spice_level is not None
            and max_spice_level is not None
            and min_spice_level > max_spice_level
        ):
            raise ValidationError("min_spice_level cannot exceed max_spice_level.")
        if max_price is not None and max_price <= 0:
            raise ValidationError("max_price must be positive.")
        if max_prep_minutes is not None and max_prep_minutes <= 0:
            raise ValidationError("max_prep_minutes must be positive.")

        veg_value = veg_type.value if isinstance(veg_type, VegType) else veg_type
        needs_post_filter = bool(diet_type) or bool(excluded_allergens)

        candidates, sql_total = self.dish_repo.search(
            restaurant_id=restaurant_id.strip() if restaurant_id else None,
            city=city,
            only_open_restaurants=only_open_restaurants,
            veg_type=veg_value,
            jain_friendly=jain_friendly,
            min_spice_level=min_spice_level,
            max_spice_level=max_spice_level,
            max_price=max_price,
            max_prep_minutes=max_prep_minutes,
            query=query,
            only_available=only_available,
            sort_by=sort_by,
            limit=None if needs_post_filter else limit,
            offset=0 if needs_post_filter else offset,
        )

        if not needs_post_filter:
            return DishSearchResult(
                items=list(candidates),
                total=sql_total,
                rejected_count=0,
                safety_disclaimer=self.safety_service.disclaimer,
            )

        safe_dishes, rejected = self.safety_service.filter_safe_dishes(
            candidates,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )
        page = safe_dishes[offset : offset + limit]
        return DishSearchResult(
            items=page,
            total=len(safe_dishes),
            rejected_count=len(rejected),
            safety_disclaimer=self.safety_service.disclaimer,
        )


def _sort_dishes(dishes: list[Dish], sort_by: str) -> list[Dish]:
    if sort_by == "price_asc":
        return sorted(dishes, key=lambda d: (d.price, -d.rating, d.id))
    if sort_by == "price_desc":
        return sorted(dishes, key=lambda d: (-d.price, -d.rating, d.id))
    if sort_by == "prep_time":
        return sorted(dishes, key=lambda d: (d.prep_minutes, -d.rating, d.id))
    if sort_by == "name":
        return sorted(dishes, key=lambda d: (d.name.lower(), d.id))
    if sort_by == "id":
        return sorted(dishes, key=lambda d: d.id)
    return sorted(dishes, key=lambda d: (-d.rating, d.price, d.id))
