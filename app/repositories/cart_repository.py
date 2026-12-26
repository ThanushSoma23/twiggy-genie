"""Shopping cart and cart item repository."""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy import delete, select
from sqlalchemy.orm import Session, selectinload

from app.models.cart import Cart, CartItem


def make_archived_session_key(session_key: str, cart_id: uuid.UUID) -> str:
    """Build a unique archived session_key for a checked-out cart within 128 chars."""
    suffix = f":checked_out:{cart_id.hex[:12]}"
    if session_key.endswith(suffix):
        return session_key
    max_base = 128 - len(suffix)
    return f"{session_key[:max_base]}{suffix}"


class CartRepository:
    """Data-access layer for `carts` and `cart_items`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, cart_id: uuid.UUID) -> Cart | None:
        stmt = select(Cart).where(Cart.id == cart_id).options(selectinload(Cart.items))
        return self.session.execute(stmt).scalar_one_or_none()

    def get_by_session_key(self, session_key: str) -> Cart | None:
        stmt = select(Cart).where(Cart.session_key == session_key).options(selectinload(Cart.items))
        return self.session.execute(stmt).scalar_one_or_none()

    def archive_checked_out_cart(self, cart: Cart) -> Cart:
        """Archive a checked-out cart's session_key without deleting the historical row."""
        cart.status = "checked_out"
        if ":checked_out:" not in cart.session_key:
            cart.session_key = make_archived_session_key(cart.session_key, cart.id)
        self.session.flush()
        return cart

    def get_or_create_by_session(
        self,
        session_key: str,
        *,
        user_id: uuid.UUID | None = None,
        currency: str = "INR",
    ) -> Cart:
        cart = self.get_by_session_key(session_key)
        if cart is not None:
            if cart.status == "active":
                return cart
            # Preserve historical checked-out cart row and free session_key for a fresh cart.
            self.archive_checked_out_cart(cart)
        cart = Cart(session_key=session_key, user_id=user_id, currency=currency, status="active")
        self.session.add(cart)
        self.session.flush()
        return cart

    def get_item(self, cart_id: uuid.UUID, dish_id: str) -> CartItem | None:
        stmt = select(CartItem).where(CartItem.cart_id == cart_id, CartItem.dish_id == dish_id)
        return self.session.execute(stmt).scalar_one_or_none()

    def upsert_item(
        self,
        cart: Cart,
        *,
        dish_id: str,
        quantity: int,
        unit_price_snapshot: Decimal,
    ) -> CartItem:
        item = self.get_item(cart.id, dish_id)
        if item is None:
            item = CartItem(
                cart_id=cart.id,
                dish_id=dish_id,
                quantity=quantity,
                unit_price_snapshot=unit_price_snapshot,
            )
            self.session.add(item)
        else:
            item.quantity = quantity
            item.unit_price_snapshot = unit_price_snapshot
        self.session.flush()
        return item

    def remove_item(self, item: CartItem) -> None:
        self.session.delete(item)
        self.session.flush()

    def clear_items(self, cart: Cart) -> None:
        self.session.execute(delete(CartItem).where(CartItem.cart_id == cart.id))
        cart.restaurant_id = None
        self.session.flush()
        self.session.expire(cart, ["items"])
