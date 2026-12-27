"""Order and order item repository."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session, selectinload

from app.models.order import Order, OrderItem


class OrderRepository:
    """Data-access layer for `orders` and `order_items`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, order_id: uuid.UUID) -> Order | None:
        stmt = select(Order).where(Order.id == order_id).options(selectinload(Order.items))
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_idempotency_key(self, idempotency_key: str) -> Order | None:
        stmt = (
            select(Order)
            .where(Order.idempotency_key == idempotency_key)
            .options(selectinload(Order.items))
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_order_number(self, order_number: str) -> Order | None:
        stmt = (
            select(Order)
            .where(Order.order_number == order_number)
            .options(selectinload(Order.items))
        )
        return self.session.execute(stmt).scalar_one_or_none()

    def list_by_user(
        self,
        user_id: uuid.UUID,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> Sequence[Order]:
        stmt = (
            select(Order)
            .where(Order.user_id == user_id)
            .options(selectinload(Order.items))
            .order_by(Order.created_at.desc())
            .limit(limit)
            .offset(offset)
        )
        return self.session.execute(stmt).scalars().all()

    def count_by_user(self, user_id: uuid.UUID) -> int:
        stmt = select(func.count(Order.id)).where(Order.user_id == user_id)
        return int(self.session.execute(stmt).scalar_one())

    def list_by_cart_id(self, cart_id: uuid.UUID) -> Sequence[Order]:
        stmt = (
            select(Order)
            .where(Order.cart_id == cart_id)
            .options(selectinload(Order.items))
            .order_by(Order.restaurant_id.asc(), Order.created_at.asc())
        )
        return self.session.execute(stmt).scalars().all()

    def create(self, order: Order, items: Sequence[OrderItem]) -> Order:
        order.items = list(items)
        self.session.add(order)
        self.session.flush()
        return order
