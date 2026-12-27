"""Shopping cart Pydantic v2 schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.common import CartStatus, DietType


class CartItemAddRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    quantity: int = Field(default=1, ge=1, le=50)
    budget_limit: Decimal | None = Field(default=None, gt=0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)


class CartItemUpdateRequest(BaseModel):
    quantity: int = Field(ge=1, le=50)
    budget_limit: Decimal | None = Field(default=None, gt=0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)


class CartItemRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    cart_id: uuid.UUID
    dish_id: str
    quantity: int
    unit_price_snapshot: Decimal


class CartRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID | None = None
    session_key: str
    restaurant_id: str | None = None
    budget_limit: Decimal | None = None
    currency: str = "INR"
    status: CartStatus
    items: list[CartItemRead] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class CartSummaryResponse(BaseModel):
    """Cart state enriched with server-calculated subtotal and safety validation."""

    cart: CartRead
    item_count: int
    subtotal: Decimal
    valid: bool
    validation_errors: list[str] = Field(default_factory=list)
    restaurant_ids: list[str] = Field(default_factory=list)
    safety_disclaimer: str
