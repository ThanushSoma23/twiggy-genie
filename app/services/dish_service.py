"""Dish menu retrieval, search, sorting, and deterministic safety filtering service."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.dish import Dish
from app.repositories.dish_repository import DishRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.common import DietType, VegType
from app.services.restaurant_service import DEFAULT_NEARBY_RADIUS_KM, MAX_NEARBY_RESTAURANTS
from app.services.safety_service import SafetyService

VALID_SORT_OPTIONS: frozenset[str] = frozenset(
    {"rating", "price_asc", "price_desc", "prep_time", "name", "id", "distance"}
)


@dataclass(frozen=True)
class DishSearchResult:
    """Result envelope returned by menu and search operations."""

    items: list[Dish]
    total: int
    rejected_count: int
    safety_disclaimer: str
    radius_km: float | None = None
    reference_lat: float | None = None
    reference_lng: float | None = None
    location_filter_mode: str = "none"
    distances: dict[str, float] = field(default_factory=dict)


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
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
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
        if (lat is None) != (lng is None):
            raise ValidationError("Provide both lat and lng, or neither.")
        if lat is not None and not (-90.0 <= lat <= 90.0):
            raise ValidationError("lat must be between -90 and 90.")
        if lng is not None and not (-180.0 <= lng <= 180.0):
            raise ValidationError("lng must be between -180 and 180.")
        if radius_km is not None and (radius_km <= 0 or radius_km > 100):
            raise ValidationError("radius_km must be greater than 0 and at most 100.")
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
        use_geo = (lat is not None and lng is not None) or (radius_km is not None)

        effective_radius: float | None = None
        ref_lat: float | None = None
        ref_lng: float | None = None
        location_filter_mode = "none"
        allowed_restaurant_ids: list[str] | None = None
        dist_by_restaurant: dict[str, float] = {}
        effective_limit = limit
        sql_city = city

        if use_geo:
            requested_radius = radius_km if radius_km is not None else DEFAULT_NEARBY_RADIUS_KM
            effective_limit = min(limit, MAX_NEARBY_RESTAURANTS)
            nearby_rows, _, ref_lat, ref_lng = self.restaurant_repo.list_restaurants_nearby(
                city=city if (lat is None or lng is None) else None,
                is_open=True if only_open_restaurants else None,
                lat=lat,
                lng=lng,
                radius_km=requested_radius,
                limit=200,
                offset=0,
            )
            if ref_lat is not None and ref_lng is not None:
                effective_radius = requested_radius
                location_filter_mode = "radius"
                sql_city = None
                for rest, dist in nearby_rows:
                    if dist is not None:
                        dist_by_restaurant[rest.id] = dist
                if restaurant_id:
                    cleaned_rid = restaurant_id.strip()
                    if cleaned_rid not in dist_by_restaurant:
                        return DishSearchResult(
                            items=[],
                            total=0,
                            rejected_count=0,
                            safety_disclaimer=self.safety_service.disclaimer,
                            radius_km=effective_radius,
                            reference_lat=ref_lat,
                            reference_lng=ref_lng,
                            location_filter_mode=location_filter_mode,
                        )
                    allowed_restaurant_ids = [cleaned_rid]
                else:
                    allowed_restaurant_ids = list(dist_by_restaurant.keys())
                    if not allowed_restaurant_ids:
                        return DishSearchResult(
                            items=[],
                            total=0,
                            rejected_count=0,
                            safety_disclaimer=self.safety_service.disclaimer,
                            radius_km=effective_radius,
                            reference_lat=ref_lat,
                            reference_lng=ref_lng,
                            location_filter_mode=location_filter_mode,
                        )
            elif city:
                # No reliable coordinates exist for this city; fall back honestly to city match.
                location_filter_mode = "city_fallback"
        elif city:
            location_filter_mode = "city_fallback"

        fetch_all = needs_post_filter or location_filter_mode == "radius"
        candidates, sql_total = self.dish_repo.search(
            restaurant_id=restaurant_id.strip() if restaurant_id else None,
            restaurant_ids=allowed_restaurant_ids,
            city=sql_city,
            only_open_restaurants=only_open_restaurants,
            veg_type=veg_value,
            jain_friendly=jain_friendly,
            min_spice_level=min_spice_level,
            max_spice_level=max_spice_level,
            max_price=max_price,
            max_prep_minutes=max_prep_minutes,
            query=query,
            only_available=only_available,
            sort_by="rating" if sort_by == "distance" else sort_by,
            limit=None if fetch_all else effective_limit,
            offset=0 if fetch_all else offset,
        )

        if needs_post_filter:
            safe_dishes, rejected = self.safety_service.filter_safe_dishes(
                candidates,
                diet_type=diet_type,
                excluded_allergens=excluded_allergens,
            )
            rejected_count = len(rejected)
        else:
            safe_dishes = list(candidates)
            rejected_count = 0

        dish_distances: dict[str, float] = {}
        if location_filter_mode == "radius":
            for d in safe_dishes:
                dist = dist_by_restaurant.get(d.restaurant_id)
                if dist is not None:
                    dish_distances[d.id] = dist
            safe_dishes = _sort_dishes(safe_dishes, sort_by, distances=dish_distances)
            total = len(safe_dishes)
            page = safe_dishes[offset : offset + effective_limit]
            page_distances = {d.id: dish_distances[d.id] for d in page if d.id in dish_distances}
            return DishSearchResult(
                items=page,
                total=total,
                rejected_count=rejected_count,
                safety_disclaimer=self.safety_service.disclaimer,
                radius_km=effective_radius,
                reference_lat=ref_lat,
                reference_lng=ref_lng,
                location_filter_mode=location_filter_mode,
                distances=page_distances,
            )

        if not needs_post_filter:
            return DishSearchResult(
                items=list(candidates),
                total=sql_total,
                rejected_count=0,
                safety_disclaimer=self.safety_service.disclaimer,
                location_filter_mode=location_filter_mode,
            )

        page = safe_dishes[offset : offset + effective_limit]
        return DishSearchResult(
            items=page,
            total=len(safe_dishes),
            rejected_count=rejected_count,
            safety_disclaimer=self.safety_service.disclaimer,
            location_filter_mode=location_filter_mode,
        )


def _sort_dishes(
    dishes: list[Dish],
    sort_by: str,
    *,
    distances: dict[str, float] | None = None,
) -> list[Dish]:
    dist_map = distances or {}
    if sort_by == "distance":
        return sorted(
            dishes,
            key=lambda d: (dist_map.get(d.id, float("inf")), -d.rating, d.price, d.id),
        )
    if sort_by == "price_asc":
        return sorted(
            dishes,
            key=lambda d: (d.price, dist_map.get(d.id, float("inf")), -d.rating, d.id),
        )
    if sort_by == "price_desc":
        return sorted(
            dishes,
            key=lambda d: (-d.price, dist_map.get(d.id, float("inf")), -d.rating, d.id),
        )
    if sort_by == "prep_time":
        return sorted(
            dishes,
            key=lambda d: (d.prep_minutes, dist_map.get(d.id, float("inf")), -d.rating, d.id),
        )
    if sort_by == "name":
        return sorted(dishes, key=lambda d: (d.name.lower(), d.id))
    if sort_by == "id":
        return sorted(dishes, key=lambda d: d.id)
    return sorted(
        dishes,
        key=lambda d: (-d.rating, dist_map.get(d.id, float("inf")), d.price, d.id),
    )
