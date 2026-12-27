"""Restaurant Pydantic v2 schemas."""

from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RestaurantBase(BaseModel):
    id: str = Field(min_length=1, max_length=10, examples=["R001"])
    name: str = Field(min_length=1, max_length=200)
    city: str = Field(min_length=1, max_length=100)
    cuisine: str = Field(min_length=1, max_length=100)
    description: str = ""
    lat: float = Field(ge=-90.0, le=90.0)
    lng: float = Field(ge=-180.0, le=180.0)
    rating: float = Field(ge=0.0, le=5.0)
    open_hours: str = Field(min_length=1, max_length=32)
    is_open: bool = True
    price_band: int = Field(ge=1, le=4)


class RestaurantCreate(RestaurantBase):
    """Validated restaurant record used for idempotent dataset seeding."""


class RestaurantRead(RestaurantBase):
    model_config = ConfigDict(from_attributes=True)

    distance_km: float | None = None
    created_at: datetime | None = None
    updated_at: datetime | None = None


class RestaurantListResponse(BaseModel):
    items: list[RestaurantRead]
    total: int
    limit: int
    offset: int
    radius_km: float | None = None
    reference_lat: float | None = None
    reference_lng: float | None = None


class RestaurantDetailResponse(RestaurantRead):
    """Restaurant detail payload with sandboxed description and untrusted-data notice."""

    wrapped_description: str
    untrusted_data_notice: str
