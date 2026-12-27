"""Restaurant discovery, details, and menu endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Query

from app.api.deps import get_dish_service, get_restaurant_service, parse_allergen_query
from app.schemas.common import APIErrorResponse, DietType
from app.schemas.dish import DishMenuResponse, DishRead
from app.schemas.restaurant import (
    RestaurantDetailResponse,
    RestaurantListResponse,
    RestaurantRead,
)
from app.services.dish_service import DishService
from app.services.restaurant_service import RestaurantService

router = APIRouter(prefix="/restaurants", tags=["restaurants"])


@router.get(
    "",
    response_model=RestaurantListResponse,
    summary="List restaurants",
    description="Discover restaurants with deterministic filtering directly from database state.",
    responses={400: {"model": APIErrorResponse}},
)
def list_restaurants(
    city: str | None = Query(default=None, description="Filter by city (case-insensitive)."),
    cuisine: str | None = Query(default=None, description="Filter by cuisine (case-insensitive)."),
    is_open: bool | None = Query(default=None, description="Filter by open status."),
    price_band: int | None = Query(default=None, ge=1, le=4),
    min_rating: float | None = Query(default=None, ge=0.0, le=5.0),
    query: str | None = Query(default=None, description="Search by restaurant name substring."),
    lat: float | None = Query(default=None, ge=-90.0, le=90.0, description="User latitude."),
    lng: float | None = Query(default=None, ge=-180.0, le=180.0, description="User longitude."),
    radius_km: float | None = Query(
        default=None,
        gt=0,
        le=100,
        description="Nearby search radius in km (results sorted closest first, max 25).",
    ),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    service: RestaurantService = Depends(get_restaurant_service),
) -> RestaurantListResponse:
    items_with_dist, total, ref_lat, ref_lng = service.list_restaurants_nearby(
        city=city,
        cuisine=cuisine,
        is_open=is_open,
        price_band=price_band,
        min_rating=min_rating,
        query=query,
        lat=lat,
        lng=lng,
        radius_km=radius_km,
        limit=limit,
        offset=offset,
    )
    effective_radius = (
        radius_km
        if radius_km is not None
        else (10.0 if (lat is not None and lng is not None) else None)
    )
    serialized: list[RestaurantRead] = []
    for item, dist in items_with_dist:
        dto = RestaurantRead.model_validate(item)
        dto.distance_km = dist
        serialized.append(dto)
    return RestaurantListResponse(
        items=serialized,
        total=total,
        limit=min(limit, 25) if effective_radius is not None else limit,
        offset=offset,
        radius_km=effective_radius,
        reference_lat=ref_lat,
        reference_lng=ref_lng,
    )


@router.get(
    "/{restaurant_id}",
    response_model=RestaurantDetailResponse,
    summary="Get restaurant details",
    description=(
        "Returns restaurant metadata along with a sandboxed `wrapped_description` "
        "and `untrusted_data_notice`."
    ),
    responses={404: {"model": APIErrorResponse}},
)
def get_restaurant(
    restaurant_id: str,
    service: RestaurantService = Depends(get_restaurant_service),
) -> RestaurantDetailResponse:
    restaurant = service.get_restaurant_details(restaurant_id)
    untrusted_view = service.get_untrusted_restaurant_view(restaurant_id)
    base = RestaurantRead.model_validate(restaurant)
    return RestaurantDetailResponse(
        **base.model_dump(),
        wrapped_description=untrusted_view.wrapped_description,
        untrusted_data_notice=untrusted_view.untrusted_data_notice,
    )


@router.get(
    "/{restaurant_id}/menu",
    response_model=DishMenuResponse,
    summary="Get restaurant menu",
    description="Retrieve a restaurant's menu with optional deterministic diet/allergen filtering.",
    responses={400: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def get_restaurant_menu(
    restaurant_id: str,
    diet_type: DietType | None = Query(default=None),
    allergens: list[str] | None = Query(
        default=None,
        description="Excluded allergens (repeat param or comma-separated).",
    ),
    only_available: bool = Query(default=True),
    sort_by: str = Query(
        default="id",
        description="Sort option: rating, price_asc, price_desc, prep_time, name, id.",
    ),
    dish_service: DishService = Depends(get_dish_service),
) -> DishMenuResponse:
    result = dish_service.get_menu(
        restaurant_id,
        diet_type=diet_type,
        excluded_allergens=parse_allergen_query(allergens),
        only_available=only_available,
        sort_by=sort_by,
    )
    return DishMenuResponse(
        restaurant_id=restaurant_id.strip(),
        items=[DishRead.model_validate(item) for item in result.items],
        total=result.total,
        rejected_count=result.rejected_count,
        safety_disclaimer=result.safety_disclaimer,
    )
