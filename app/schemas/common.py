"""Shared schema enums, constants, and API envelope types."""

from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class VegType(StrEnum):
    VEG = "veg"
    EGG = "egg"
    NONVEG = "nonveg"


class DietType(StrEnum):
    VEG = "veg"
    JAIN = "jain"
    EGG = "egg"
    NONVEG = "nonveg"


class AllergenSeverity(StrEnum):
    AVOID = "avoid"
    STRICT = "strict"


class CartStatus(StrEnum):
    ACTIVE = "active"
    CHECKED_OUT = "checked_out"


class OrderStatus(StrEnum):
    PENDING_CONFIRMATION = "pending_confirmation"
    CONFIRMED = "confirmed"
    PREPARING = "preparing"
    OUT_FOR_DELIVERY = "out_for_delivery"
    DELIVERED = "delivered"
    CANCELLED = "cancelled"


class APIErrorResponse(BaseModel):
    """Consistent error response payload for REST API and Floot integration."""

    error: str
    code: str
    details: dict[str, Any] = Field(default_factory=dict)


class PageInfo(BaseModel):
    total: int = Field(ge=0)
    limit: int = Field(ge=1)
    offset: int = Field(ge=0)
