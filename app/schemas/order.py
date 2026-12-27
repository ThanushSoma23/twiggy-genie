"""Order Pydantic v2 schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import DietType, OrderStatus


class OrderDestinationGroupRequest(BaseModel):
    destination_id: str | None = Field(default=None, max_length=64)
    label: str | None = Field(default=None, max_length=120)
    recipient_name: str | None = Field(default=None, max_length=120)
    recipient_phone: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, max_length=100)
    delivery_instructions: str | None = Field(default=None, max_length=300)
    delivery_address: str = Field(min_length=3, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    dish_ids: list[str] = Field(min_length=1)


class OrderPreviewRequest(BaseModel):
    delivery_address: str = Field(min_length=3, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)
    group_order_id: str | None = Field(default=None, max_length=64)
    group_order_name: str | None = Field(default=None, max_length=120)
    group_occasion: str | None = Field(default=None, max_length=64)
    destinations: list[OrderDestinationGroupRequest] | None = Field(
        default=None,
        description=(
            "Optional per-destination delivery groups for combined multi-location checkout."
        ),
    )


class OrderConfirmRequest(BaseModel):
    order_id: uuid.UUID
    confirmation_token: str = Field(min_length=8, max_length=256)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    user_confirmed: bool
    high_value_confirmed: bool = False
    delivery_address: str | None = Field(default=None, max_length=500)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class ETAEstimateRead(BaseModel):
    prep_minutes: int
    travel_minutes: int
    total_eta_minutes: int
    distance_km: float
    is_provisional: bool
    provider_name: str
    estimate_label: str
    disclaimer: str


class OrderItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_id: uuid.UUID
    dish_id: str
    dish_name_snapshot: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    dietary_snapshot: dict[str, Any] = Field(default_factory=dict)


class OrderRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    order_number: str
    user_id: uuid.UUID | None = None
    restaurant_id: str
    cart_id: uuid.UUID | None = None
    idempotency_key: str
    status: OrderStatus
    currency: str = "INR"
    subtotal: Decimal
    delivery_fee: Decimal
    tax: Decimal
    total_amount: Decimal
    delivery_address: str
    delivery_lat: float | None = None
    delivery_lng: float | None = None
    eta_minutes: int | None = None
    eta_is_provisional: bool = True
    high_value_confirmed: bool = False
    safety_summary: dict[str, Any] = Field(default_factory=dict)
    confirmed_at: datetime | None = None
    items: list[OrderItemRead] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class OrderPreviewGroupRead(BaseModel):
    order: OrderRead
    confirmation_token: str
    eta: ETAEstimateRead
    requires_high_value_confirmation: bool


class OrderPreviewResponse(BaseModel):
    order: OrderRead
    confirmation_token: str
    eta: ETAEstimateRead
    requires_high_value_confirmation: bool
    high_value_threshold: Decimal
    safety_disclaimer: str
    orders: list[OrderPreviewGroupRead] = Field(default_factory=list)
    combined_subtotal: Decimal | None = None
    combined_delivery_fee: Decimal | None = None
    combined_tax: Decimal | None = None
    combined_total_amount: Decimal | None = None
    is_multi_restaurant: bool = False


class OrderConfirmResponse(BaseModel):
    order: OrderRead
    replayed: bool
    orders: list[OrderRead] = Field(default_factory=list)


class OrderListResponse(BaseModel):
    items: list[OrderRead]
    total: int
    limit: int
    offset: int
