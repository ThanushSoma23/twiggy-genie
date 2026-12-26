"""Order and order item ORM models with idempotency and confirmation tracking."""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    Uuid,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.types import JSONType

if TYPE_CHECKING:
    from app.models.restaurant import Restaurant
    from app.models.user import User


class Order(TimestampMixin, Base):
    """Customer order supporting preview tokens, >INR 2,000 re-confirmation, and idempotency."""

    __tablename__ = "orders"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_number: Mapped[str] = mapped_column(String(40), nullable=False, unique=True)
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("users.id", ondelete="SET NULL"),
        nullable=True,
    )
    restaurant_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("restaurants.id", ondelete="RESTRICT"),
        nullable=False,
    )
    cart_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("carts.id", ondelete="SET NULL"),
        nullable=True,
    )
    idempotency_key: Mapped[str] = mapped_column(String(128), nullable=False, unique=True)
    status: Mapped[str] = mapped_column(
        String(32),
        nullable=False,
        default="pending_confirmation",
    )
    currency: Mapped[str] = mapped_column(String(8), nullable=False, default="INR")
    subtotal: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    delivery_fee: Mapped[Decimal] = mapped_column(
        Numeric(10, 2),
        nullable=False,
        default=Decimal("0"),
    )
    tax: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False, default=Decimal("0"))
    total_amount: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)

    delivery_address: Mapped[str] = mapped_column(Text, nullable=False)
    delivery_lat: Mapped[float | None] = mapped_column(Float, nullable=True)
    delivery_lng: Mapped[float | None] = mapped_column(Float, nullable=True)
    eta_minutes: Mapped[int | None] = mapped_column(Integer, nullable=True)
    eta_is_provisional: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    confirmation_token: Mapped[str | None] = mapped_column(String(128), nullable=True)
    high_value_confirmed: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    safety_summary: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped[User | None] = relationship(back_populates="orders")
    restaurant: Mapped[Restaurant] = relationship()
    items: Mapped[list[OrderItem]] = relationship(
        back_populates="order",
        cascade="all, delete-orphan",
    )

    __table_args__ = (
        CheckConstraint(
            "status IN ('pending_confirmation', 'confirmed', 'preparing', "
            "'out_for_delivery', 'delivered', 'cancelled')",
            name="status_valid",
        ),
        CheckConstraint("subtotal >= 0", name="subtotal_nonnegative"),
        CheckConstraint("delivery_fee >= 0", name="delivery_fee_nonnegative"),
        CheckConstraint("tax >= 0", name="tax_nonnegative"),
        CheckConstraint("total_amount >= 0", name="total_amount_nonnegative"),
        CheckConstraint("eta_minutes IS NULL OR eta_minutes >= 0", name="eta_nonnegative"),
        Index("ix_orders_user_id_created_at", "user_id", "created_at"),
        Index("ix_orders_restaurant_id", "restaurant_id"),
        Index("ix_orders_status", "status"),
        Index("ix_orders_idempotency_key", "idempotency_key"),
    )


class OrderItem(TimestampMixin, Base):
    """Immutable dish line-item snapshot captured when an order is created."""

    __tablename__ = "order_items"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    order_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(as_uuid=True),
        ForeignKey("orders.id", ondelete="CASCADE"),
        nullable=False,
    )
    dish_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("dishes.id", ondelete="RESTRICT"),
        nullable=False,
    )
    dish_name_snapshot: Mapped[str] = mapped_column(String(200), nullable=False)
    quantity: Mapped[int] = mapped_column(Integer, nullable=False)
    unit_price: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    line_total: Mapped[Decimal] = mapped_column(Numeric(10, 2), nullable=False)
    dietary_snapshot: Mapped[dict[str, Any]] = mapped_column(JSONType, nullable=False, default=dict)

    order: Mapped[Order] = relationship(back_populates="items")

    __table_args__ = (
        CheckConstraint("quantity > 0", name="quantity_positive"),
        CheckConstraint("unit_price >= 0", name="unit_price_nonnegative"),
        CheckConstraint("line_total >= 0", name="line_total_nonnegative"),
        Index("ix_order_items_order_id", "order_id"),
    )
