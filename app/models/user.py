"""User, dietary profile, and allergen preference ORM models."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.cart import Cart
    from app.models.order import Order


class User(TimestampMixin, Base):
    """Application user account (supports both registered users and guest profiles)."""

    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    email: Mapped[str | None] = mapped_column(String(255), unique=True, nullable=True)
    full_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    default_city: Mapped[str | None] = mapped_column(String(100), nullable=True)
    default_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    default_address: Mapped[str | None] = mapped_column(Text, nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    dietary_profile: Mapped[UserDietaryProfile | None] = relationship(
        back_populates="user",
        uselist=False,
        cascade="all, delete-orphan",
    )
    allergen_preferences: Mapped[list[UserAllergenPreference]] = relationship(
        back_populates="user",
        cascade="all, delete-orphan",
    )
    carts: Mapped[list[Cart]] = relationship(back_populates="user")
    orders: Mapped[list[Order]] = relationship(back_populates="user")

    __table_args__ = (Index("ix_users_email", "email"),)

    def __repr__(self) -> str:
        return f"<User id={self.id!r} email={self.email!r}>"


class UserDietaryProfile(TimestampMixin, Base):
    """User dietary preference settings enforced deterministically by backend services."""

    __tablename__ = "user_dietary_profiles"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        unique=True,
    )
    diet_type: Mapped[str] = mapped_column(String(16), nullable=False, default="nonveg")
    max_spice_level: Mapped[int | None] = mapped_column(Integer, nullable=True)
    default_budget: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    notes: Mapped[str | None] = mapped_column(Text, nullable=True)

    user: Mapped[User] = relationship(back_populates="dietary_profile")

    __table_args__ = (
        CheckConstraint(
            "diet_type IN ('veg', 'jain', 'egg', 'nonveg')",
            name="diet_type_valid",
        ),
        CheckConstraint(
            "max_spice_level IS NULL OR (max_spice_level >= 0 AND max_spice_level <= 5)",
            name="max_spice_level_range",
        ),
        CheckConstraint(
            "default_budget IS NULL OR default_budget > 0",
            name="default_budget_positive",
        ),
        Index("ix_user_dietary_profiles_user_id", "user_id"),
    )


class UserAllergenPreference(TimestampMixin, Base):
    """Individual allergen exclusion entry for a user."""

    __tablename__ = "user_allergen_preferences"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
    )
    allergen: Mapped[str] = mapped_column(String(64), nullable=False)
    severity: Mapped[str] = mapped_column(String(16), nullable=False, default="strict")

    user: Mapped[User] = relationship(back_populates="allergen_preferences")

    __table_args__ = (
        UniqueConstraint("user_id", "allergen", name="user_allergen"),
        CheckConstraint("severity IN ('avoid', 'strict')", name="severity_valid"),
        Index("ix_user_allergen_preferences_user_id", "user_id"),
        Index("ix_user_allergen_preferences_allergen", "allergen"),
    )
