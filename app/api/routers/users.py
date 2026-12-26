"""User profile, dietary preferences, and allergen exclusion endpoints."""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.api.deps import get_authenticated_user, rate_limit_write
from app.db.session import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.common import APIErrorResponse
from app.schemas.user import DietaryProfileUpdate, UserProfileRead

router = APIRouter(prefix="/users", tags=["users"])


@router.get(
    "/me/profile",
    response_model=UserProfileRead,
    summary="Get current user profile",
    description=(
        "Returns the authenticated user's profile, dietary preference, and allergen exclusions. "
        "Identity is derived strictly from the verified Supabase Auth JWT."
    ),
    responses={
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
    },
)
def get_my_profile(
    user: User = Depends(get_authenticated_user),
) -> UserProfileRead:
    return UserProfileRead.model_validate(user)


@router.put(
    "/me/profile",
    response_model=UserProfileRead,
    summary="Update current user profile",
    description=(
        "Updates dietary preferences, allergen exclusions, and optional default location/budget."
    ),
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        422: {"model": APIErrorResponse},
        429: {"model": APIErrorResponse},
    },
)
def update_my_profile(
    payload: DietaryProfileUpdate,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> UserProfileRead:
    repo = UserRepository(session)
    if payload.full_name is not None:
        user.full_name = payload.full_name.strip() or None
    if payload.default_city is not None:
        user.default_city = payload.default_city.strip() or None
    if payload.default_lat is not None:
        user.default_lat = payload.default_lat
    if payload.default_lng is not None:
        user.default_lng = payload.default_lng
    if payload.default_address is not None:
        user.default_address = payload.default_address.strip() or None

    repo.upsert_dietary_profile(
        user.id,
        diet_type=payload.diet_type.value,
        max_spice_level=payload.max_spice_level,
        default_budget=payload.default_budget,
        notes=payload.notes,
    )
    repo.replace_allergens(
        user.id,
        [(item.allergen, item.severity.value) for item in payload.allergens],
    )
    session.commit()
    session.expire(user, ["dietary_profile", "allergen_preferences"])
    refreshed = repo.get_by_id(user.id)
    assert refreshed is not None
    return UserProfileRead.model_validate(refreshed)
