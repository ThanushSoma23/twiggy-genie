"""Pydantic v2 schemas for Group Celebration Orders."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, Field

from app.schemas.common import DietType
from app.schemas.order import OrderConfirmResponse, OrderPreviewResponse, OrderRead


class GroupRecipientCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    phone: str = Field(default="", max_length=32)
    city: str = Field(min_length=1, max_length=100)
    address: str = Field(min_length=3, max_length=500)
    instructions: str = Field(default="", max_length=300)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)


class GroupRecipientUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    phone: str | None = Field(default=None, max_length=32)
    city: str | None = Field(default=None, min_length=1, max_length=100)
    address: str | None = Field(default=None, min_length=3, max_length=500)
    instructions: str | None = Field(default=None, max_length=300)
    lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet_type: DietType | None = None
    excluded_allergens: list[str] | None = None


class GroupRecipientRead(BaseModel):
    id: str
    name: str
    phone: str = ""
    city: str
    address: str
    instructions: str = ""
    lat: float | None = None
    lng: float | None = None
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    assigned_dish_ids: list[str] = Field(default_factory=list)


class GroupOrderCreateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=120)
    occasion: str = Field(default="Celebration", max_length=64)
    recipients: list[GroupRecipientCreateRequest] = Field(default_factory=list)


class GroupOrderUpdateRequest(BaseModel):
    name: str | None = Field(default=None, min_length=1, max_length=120)
    occasion: str | None = Field(default=None, max_length=64)
    active_recipient_id: str | None = Field(default=None, max_length=64)


class GroupDishAssignmentRequest(BaseModel):
    dish_id: str = Field(min_length=1, max_length=10)
    recipient_id: str = Field(min_length=1, max_length=64)


class GroupOrderRead(BaseModel):
    id: str
    name: str
    occasion: str
    status: str = "draft"
    active_recipient_id: str | None = None
    recipients: list[GroupRecipientRead] = Field(default_factory=list)
    item_assignments: dict[str, str] = Field(default_factory=dict)
    checkout_group_id: str | None = None
    orders: list[OrderRead] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None


class GroupOrderListResponse(BaseModel):
    drafts: list[GroupOrderRead] = Field(default_factory=list)
    confirmed_groups: list[GroupOrderRead] = Field(default_factory=list)


class GroupOrderPreviewRequest(BaseModel):
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class GroupOrderConfirmRequest(BaseModel):
    order_id: uuid.UUID
    confirmation_token: str = Field(min_length=8, max_length=256)
    idempotency_key: str | None = Field(default=None, min_length=1, max_length=128)
    user_confirmed: bool
    high_value_confirmed: bool = False
    diet_type: DietType | None = None
    excluded_allergens: list[str] = Field(default_factory=list)
    budget_limit: Decimal | None = Field(default=None, gt=0)


class GroupOrderPreviewResponse(OrderPreviewResponse):
    group_order_id: str


class GroupOrderConfirmResponse(OrderConfirmResponse):
    group_order_id: str
