"""Dish Pydantic v2 schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import VegType


class DishBase(BaseModel):
    id: str = Field(min_length=1, max_length=10, examples=["D0001"])
    restaurant_id: str = Field(min_length=1, max_length=10, examples=["R001"])
    name: str = Field(min_length=1, max_length=200)
    veg_type: VegType
    jain_friendly: bool = False
    spice_level: int = Field(ge=0, le=5, description="0 (mild/none) to 5 (very spicy)")
    allergens: list[str] = Field(default_factory=list)
    price: int = Field(gt=0, description="Dish price in INR rupees")
    prep_minutes: int = Field(gt=0)
    rating: float = Field(ge=0.0, le=5.0)
    is_available: bool = True

    @field_validator("allergens", mode="before")
    @classmethod
    def _normalize_allergens(cls, value: list[str] | None) -> list[str]:
        if value is None:
            return []
        return [str(item).strip().lower() for item in value if str(item).strip()]


class DishCreate(DishBase):
    """Validated dish record used for idempotent dataset seeding."""


class DishRead(DishBase):
    model_config = ConfigDict(from_attributes=True)

    distance_km: float | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class DishListResponse(BaseModel):
    items: list[DishRead]
    total: int
    limit: int
    offset: int


class DishMenuResponse(BaseModel):
    restaurant_id: str
    items: list[DishRead]
    total: int
    rejected_count: int
    safety_disclaimer: str


class DishSearchResponse(DishListResponse):
    rejected_count: int
    safety_disclaimer: str
