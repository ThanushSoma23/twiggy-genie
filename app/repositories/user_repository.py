"""User, dietary profile, and allergen preference repository."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.models.user import User, UserAllergenPreference, UserDietaryProfile


class UserRepository:
    """Data-access layer for users and dietary/allergen preferences."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, user_id: uuid.UUID) -> User | None:
        stmt = (
            select(User)
            .where(User.id == user_id)
            .options(
                selectinload(User.dietary_profile),
                selectinload(User.allergen_preferences),
            )
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_email(self, email: str) -> User | None:
        stmt = (
            select(User)
            .where(User.email == email.strip().lower())
            .options(
                selectinload(User.dietary_profile),
                selectinload(User.allergen_preferences),
            )
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def create(
        self,
        *,
        email: str | None = None,
        full_name: str | None = None,
        hashed_password: str | None = None,
        default_city: str | None = None,
        default_lat: float | None = None,
        default_lng: float | None = None,
        default_address: str | None = None,
    ) -> User:
        user = User(
            email=email.strip().lower() if email else None,
            full_name=full_name,
            hashed_password=hashed_password,
            default_city=default_city,
            default_lat=default_lat,
            default_lng=default_lng,
            default_address=default_address,
        )
        self.session.add(user)
        self.session.flush()
        return user

    def upsert_dietary_profile(
        self,
        user_id: uuid.UUID,
        *,
        diet_type: str,
        max_spice_level: int | None = None,
        default_budget: Decimal | None = None,
        notes: str | None = None,
    ) -> UserDietaryProfile:
        stmt = select(UserDietaryProfile).where(UserDietaryProfile.user_id == user_id)
        profile = self.session.execute(stmt).scalar_one_or_none()
        if profile is None:
            profile = UserDietaryProfile(
                user_id=user_id,
                diet_type=diet_type,
                max_spice_level=max_spice_level,
                default_budget=default_budget,
                notes=notes,
            )
            self.session.add(profile)
        else:
            profile.diet_type = diet_type
            profile.max_spice_level = max_spice_level
            profile.default_budget = default_budget
            profile.notes = notes
        self.session.flush()
        return profile

    def replace_allergens(
        self,
        user_id: uuid.UUID,
        allergens: Sequence[tuple[str, str]],
    ) -> list[UserAllergenPreference]:
        """Replace a user's allergen list atomically inside the active transaction."""
        self.session.execute(
            delete(UserAllergenPreference).where(UserAllergenPreference.user_id == user_id)
        )
        deduped: dict[str, str] = {}
        for allergen, severity in allergens:
            key = allergen.strip().lower()
            if key:
                deduped[key] = severity
        records = [
            UserAllergenPreference(user_id=user_id, allergen=key, severity=sev)
            for key, sev in sorted(deduped.items())
        ]
        self.session.add_all(records)
        self.session.flush()
        return records
