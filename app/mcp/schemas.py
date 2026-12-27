"""Typed Pydantic v2 input/output schemas for all 14 Twiggy Genie MCP tools."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, Field, field_validator

from app.schemas.cart import CartSummaryResponse
from app.schemas.common import DietType, VegType
from app.schemas.dish import DishRead
from app.schemas.order import ETAEstimateRead, OrderPreviewResponse, OrderRead
from app.schemas.restaurant import RestaurantDetailResponse, RestaurantRead


class MCPToolError(BaseModel):
    """Structured safe error envelope returned by MCP tools on failure."""

    ok: bool = False
    code: str
    error: str


class SearchRestaurantsInput(BaseModel):
    city: str | None = None
    cuisine: str | None = None
    is_open: bool | None = None
    price_band: int | None = Field(default=None, ge=1, le=4)
    min_rating: float | None = Field(default=None, ge=0.0, le=5.0)
    query: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    radius_km: float | None = Field(default=None, gt=0, le=100)
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)


class SearchRestaurantsOutput(BaseModel):
    ok: bool = True
    items: list[RestaurantRead]
    total: int
    untrusted_data_notice: str
    radius_km: float | None = None
    reference_lat: float | None = None
    reference_lng: float | None = None


class GetRestaurantDetailsInput(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=10)


class GetRestaurantDetailsOutput(BaseModel):
    ok: bool = True
    restaurant: RestaurantDetailResponse


_VALID_SORT_BY: frozenset[str] = frozenset(
    {"rating", "price_asc", "price_desc", "prep_time", "name", "id", "distance"}
)
_SORT_BY_ALIASES: dict[str, str] = {
    "price": "price_asc",
    "price_low": "price_asc",
    "low_to_high": "price_asc",
    "lowest_price": "price_asc",
    "cheapest": "price_asc",
    "price_high": "price_desc",
    "high_to_low": "price_desc",
    "highest_price": "price_desc",
    "expensive": "price_desc",
    "prep": "prep_time",
    "prep_minutes": "prep_time",
    "fastest": "prep_time",
    "quickest": "prep_time",
    "popular": "rating",
    "popularity": "rating",
    "best": "rating",
    "top": "rating",
    "rating_desc": "rating",
    "highest_rated": "rating",
    "closest": "distance",
    "nearest": "distance",
    "nearby": "distance",
    "distance_asc": "distance",
}


def normalize_sort_by(value: Any, *, default: str = "rating") -> str:
    """Safely normalize LLM/caller sort_by inputs to a supported canonical value."""
    if not isinstance(value, str):
        return default
    cleaned = value.strip().lower().replace("-", "_").replace(" ", "_")
    if not cleaned:
        return default
    if cleaned in _VALID_SORT_BY:
        return cleaned
    return _SORT_BY_ALIASES.get(cleaned, default)


class GetMenuInput(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=10)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    only_available: bool = True
    sort_by: str = "id"

    @field_validator("sort_by", mode="before")
    @classmethod
    def _coerce_sort_by(cls, value: Any) -> str:
        return normalize_sort_by(value, default="id")

    @field_validator("excluded_allergens", mode="before")
    @classmethod
    def _coerce_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [p.strip() for p in value.split(",") if p.strip()]
        return list(value) if isinstance(value, (list, tuple, set)) else []


class GetMenuOutput(BaseModel):
    ok: bool = True
    restaurant_id: str
    items: list[DishRead]
    total: int
    rejected_count: int
    safety_disclaimer: str


class SearchDishesInput(BaseModel):
    restaurant_id: str | None = None
    city: str | None = None
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    radius_km: float | None = Field(default=None, gt=0, le=100)
    only_open_restaurants: bool = True
    veg_type: VegType | None = None
    jain_friendly: bool | None = None
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    min_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_spice_level: int | None = Field(default=None, ge=0, le=5)
    max_price: int | None = Field(default=None, gt=0)
    max_prep_minutes: int | None = Field(default=None, gt=0)
    query: str | None = None
    sort_by: str = "rating"
    limit: int = Field(default=20, ge=1, le=100)
    offset: int = Field(default=0, ge=0)

    @field_validator("sort_by", mode="before")
    @classmethod
    def _coerce_sort_by(cls, value: Any) -> str:
        return normalize_sort_by(value, default="rating")

    @field_validator("excluded_allergens", mode="before")
    @classmethod
    def _coerce_allergens(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            return [p.strip() for p in value.split(",") if p.strip()]
        return list(value) if isinstance(value, (list, tuple, set)) else []


class SearchDishesOutput(BaseModel):
    ok: bool = True
    items: list[DishRead]
    total: int
    rejected_count: int
    safety_disclaimer: str
    radius_km: float | None = None
    reference_lat: float | None = None
    reference_lng: float | None = None
    location_filter_mode: str = "none"


class CheckDietaryConstraintsInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    diet_type: DietType


class CheckAllergensInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    excluded_allergens: list[str] = Field(default_factory=list)


class SafetyCheckOutput(BaseModel):
    ok: bool = True
    dish_id: str
    dish_name: str
    allowed: bool
    diet_ok: bool
    allergen_ok: bool
    violations: list[str] = Field(default_factory=list)
    conflicting_allergens: list[str] = Field(default_factory=list)
    declared_allergens: list[str] = Field(default_factory=list)
    metadata_incomplete: bool = False
    disclaimer: str


class AddToCartInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, ge=1, le=50)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class UpdateCartInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(ge=1, le=50)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class RemoveFromCartInput(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)


class GetCartInput(BaseModel):
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)


class CartToolOutput(BaseModel):
    ok: bool = True
    summary: CartSummaryResponse


class CalculateDeliveryETAInput(BaseModel):
    restaurant_id: str = Field(min_length=1, max_length=10)
    dish_ids: list[str] = Field(min_length=1)
    dest_lat: float = Field(ge=-90.0, le=90.0)
    dest_lng: float = Field(ge=-180.0, le=180.0)


class CalculateDeliveryETAOutput(BaseModel):
    ok: bool = True
    restaurant_id: str
    eta: ETAEstimateRead


class PreviewOrderInput(BaseModel):
    delivery_address: str = Field(min_length=3, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class PreviewOrderOutput(BaseModel):
    ok: bool = True
    preview: OrderPreviewResponse


class ConfirmOrderInput(BaseModel):
    order_id: uuid.UUID
    confirmation_token: str = Field(min_length=8, max_length=256)
    idempotency_key: str = Field(min_length=1, max_length=128)
    user_confirmed: bool
    high_value_confirmed: bool = False
    delivery_address: str | None = Field(default=None, max_length=500)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class ConfirmOrderOutput(BaseModel):
    ok: bool = True
    order: OrderRead
    replayed: bool


class GetOrderStatusInput(BaseModel):
    order_id: uuid.UUID


class GetOrderStatusOutput(BaseModel):
    ok: bool = True
    order: OrderRead


def error_dict(code: str, error: str) -> dict[str, Any]:
    return MCPToolError(code=code, error=error).model_dump(mode="json")
