"""Dish search, filtering, and sorting endpoint."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_dish_service, parse_allergen_query
from app.schemas.common import APIErrorResponse, DietType, VegType
from app.schemas.dish import DishRead, DishSearchResponse
from app.services.dish_service import DishService

router = APIRouter(prefix="/dishes", tags=["dishes"])


@router.get(
    "",
    response_model=DishSearchResponse,
    summary="Search dishes",
    description=(
        "Search and filter dishes across restaurants with deterministic dietary and allergen "
        "enforcement via SafetyService."
    ),
    responses={400: {"model": APIErrorResponse}},
)
def search_dishes(
    restaurant_id: str | None = Query(default=None),
    city: str | None = Query(default=None),
    only_open_restaurants: bool = Query(default=False),
    veg_type: VegType | None = Query(default=None),
    jain_friendly: bool | None = Query(default=None),
    diet_type: DietType | None = Query(default=None),
    allergens: list[str] | None = Query(
        default=None,
        description="Excluded allergens (repeat param or comma-separated).",
    ),
    min_spice_level: int | None = Query(default=None, ge=0, le=5),
    max_spice_level: int | None = Query(default=None, ge=0, le=5),
    max_price: int | None = Query(default=None, gt=0),
    max_prep_minutes: int | None = Query(default=None, gt=0),
    query: str | None = Query(default=None, description="Substring match on dish name."),
    only_available: bool = Query(default=True),
    sort_by: str = Query(
        default="rating",
        description="Sort option: rating, price_asc, price_desc, prep_time, name, id.",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: DishService = Depends(get_dish_service),
) -> DishSearchResponse:
    result = service.search_dishes(
        restaurant_id=restaurant_id,
        city=city,
        only_open_restaurants=only_open_restaurants,
        veg_type=veg_type,
        jain_friendly=jain_friendly,
        diet_type=diet_type,
        excluded_allergens=parse_allergen_query(allergens),
        min_spice_level=min_spice_level,
        max_spice_level=max_spice_level,
        max_price=max_price,
        max_prep_minutes=max_prep_minutes,
        query=query,
        only_available=only_available,
        sort_by=sort_by,
        limit=limit,
        offset=offset,
    )
    return DishSearchResponse(
        items=[DishRead.model_validate(item) for item in result.items],
        total=result.total,
        rejected_count=result.rejected_count,
        limit=limit,
        offset=offset,
        safety_disclaimer=result.safety_disclaimer,
    )
