"""Shopping cart and cart item ORM models."""

from __future__ import annotations

import uuid
from decimal import Decimal
from typing import TYPE_CHECKING

from sqlalchemy import (
    CheckConstraint,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    UniqueConstraint,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.dish import Dish
    from app.models.restaurant import Restaurant
    from app.models.user import User


class Cart(TimestampMixin, Base):
    """Active or checked-out cart bound to a session key (and optional user)."""

    __tablename__ = "carts"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    session_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    restaurant_id: Mapped[str | None] = mapped_column(
        String(10),
        ForeignKey("restaurants.id", ondelete="SET NULL"),
        nullable=True,
    )
    budget_limit: Mapped[Decimal | None] = mapped_column(Numeric(10, 2), nullable=True)
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")

    user: Mapped[User | None] = relationship(back_populates="carts")
    restaurant: Mapped[Restaurant | None] = relationship()
    items: Mapped[list[CartItem]] = relationship(
        back_populates="cart",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint("status IN ('active', 'checked_out')", name="status_valid"),
        CheckConstraint(
            "budget_limit IS NULL OR budget_limit > 0",
            name="budget_limit_positive",
        ),
        Index("ix_carts_user_id_status", "user_id", "status"),
        Index("ix_carts_session_key", "session_key"),
    )


class CartItem(TimestampMixin, Base):
    """Single dish line inside a shopping cart."""

    __tablename__ = "cart_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    cart_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price_snapshot: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    cart: Mapped[Cart] = relationship(back_populates="items")
    dish: Mapped[Dish] = relationship()

    __table_args__ = (
        UniqueConstraint("cart_id", "dish_id", name="cart_dish"),
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price_snapshot >= 0", name="unit_price_nonnegative"),
        Index("ix_cart_items_cart_id", "cart_id"),
        Index("ix_cart_items_dish_id", "dish_id"),
    )
