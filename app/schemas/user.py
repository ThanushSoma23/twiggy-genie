"""User, dietary profile, and allergen preference schemas."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.schemas.common import AllergenSeverity, DietType


class AllergenPreferenceInput(BaseModel):
    allergen: str = Field(min_length=1, max_length=64)
    severity: AllergenSeverity = AllergenSeverity.STRICT

    @field_validator("allergen", mode="before")
    @classmethod
    def _normalize_allergen(cls, value: str) -> str:
        return value.strip().lower()


class AllergenPreferenceRead(AllergenPreferenceInput):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID


class DietaryProfileUpdate(BaseModel):
    diet_type: DietType = DietType.NONVEG
    max_spice_level: int | None = Field(default=None, ge=0, le=5)
    default_budget: Decimal | None = Field(default=None, gt=0)
    notes: str | None = None
    full_name: str | None = Field(default=None, max_length=200)
    default_city: str | None = Field(default=None, max_length=100)
    default_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    default_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    default_address: str | None = Field(default=None, max_length=500)
    allergens: list[AllergenPreferenceInput] = Field(default_factory=list)


class DietaryProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    user_id: uuid.UUID
    diet_type: DietType
    max_spice_level: int | None = None
    default_budget: Decimal | None = None
    notes: str | None = None


class UserProfileRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    email: str | None = None
    full_name: str | None = None
    default_city: str | None = None
    default_lat: float | None = None
    default_lng: float | None = None
    default_address: str | None = None
    is_active: bool = True
    dietary_profile: DietaryProfileRead | None = None
    allergen_preferences: list[AllergenPreferenceRead] = Field(default_factory=list)
    created_at: datetime | None = None
    updated_at: datetime | None = None
