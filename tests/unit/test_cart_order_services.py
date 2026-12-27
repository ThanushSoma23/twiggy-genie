"""Unit tests for CartService and OrderService business rules & prompt-injection defense."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import (
    BudgetExceededError,
    ConfirmationRequiredError,
    ConflictError,
    HighValueConfirmationRequiredError,
    RestaurantClosedError,
    SafetyViolationError,
    ValidationError,
)
from app.models.dish import Dish
from app.models.order import Order
from app.models.restaurant import Restaurant
from app.services.cart_service import CartService
from app.services.order_service import OrderService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


def _seed_v1(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def test_cart_quantity_closed_mixed_budget_and_safety_rules(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)

    # Quantity validation.
    with pytest.raises(ValidationError):
        cart_svc.add_item("s1", "D0001", quantity=0)
    with pytest.raises(ValidationError):
        cart_svc.add_item("s1", "D0001", quantity=-2)
    with pytest.raises(ValidationError):
        cart_svc.add_item("s1", "D0001", quantity=51)

    # Closed restaurant R013 must never accept items (D0301 belongs to R013).
    closed_dish = sqlite_session.query(Dish).filter_by(restaurant_id="R013").first()
    assert closed_dish is not None
    with pytest.raises(RestaurantClosedError):
        cart_svc.add_item("s1", closed_dish.id, quantity=1)

    # Dietary violation: D0002 is nonveg at R001.
    with pytest.raises(SafetyViolationError):
        cart_svc.add_item("s1", "D0002", quantity=1, diet_type="veg")

    # Add valid veg dish D0001 (INR 343 at R001).
    cart = cart_svc.add_item("s1", "D0001", quantity=1, diet_type="veg")
    assert cart.restaurant_id == "R001"
    assert len(cart.items) == 1

    # Mixed-restaurant cart is now allowed; restaurant_id clears to None when multi-restaurant.
    other_open_dish = sqlite_session.query(Dish).filter_by(restaurant_id="R002").first()
    assert other_open_dish is not None
    cart = cart_svc.add_item("s1", other_open_dish.id, quantity=1)
    assert cart.restaurant_id is None
    assert {item.dish_id for item in cart.items} == {"D0001", other_open_dish.id}

    # Remove second restaurant item -> restaurant_id reverts cleanly to R001.
    cart = cart_svc.remove_item("s1", other_open_dish.id)
    assert cart.restaurant_id == "R001"
    assert len(cart.items) == 1

    # Budget limit enforcement on update and add.
    with pytest.raises(BudgetExceededError):
        cart_svc.update_item("s1", "D0001", quantity=2, budget_limit=Decimal("500.00"))

    # Remove last item resets restaurant lock cleanly.
    cart = cart_svc.remove_item("s1", "D0001")
    assert cart.items == []
    assert cart.restaurant_id is None


def test_order_preview_explicit_confirmation_and_idempotency(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session, high_value_order_threshold=2000)

    cart_svc.add_item("s-order", "D0001", quantity=1, diet_type="veg")
    preview = order_svc.preview_order(
        "s-order",
        delivery_address="Indiranagar, Bengaluru",
        delivery_lat=12.9716,
        delivery_lng=77.5946,
        diet_type="veg",
    )
    assert preview.order.status == "pending_confirmation"
    assert preview.order.confirmed_at is None
    assert preview.eta.is_provisional is True
    assert preview.requires_high_value_confirmation is False
    assert "cross-contamination" in preview.safety_disclaimer.lower()

    # Must refuse without explicit user confirmation.
    with pytest.raises(ConfirmationRequiredError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-1",
            user_confirmed=False,
        )

    # Must refuse with invalid token.
    with pytest.raises(ConfirmationRequiredError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token="wrong-token",
            idempotency_key="idem-1",
            user_confirmed=True,
        )

    # Must refuse silent delivery-address override.
    with pytest.raises(ValidationError, match="delivery_address does not match"):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-1",
            user_confirmed=True,
            delivery_address="221B Baker Street",
        )

    # Valid confirmation succeeds and clears cart.
    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-1",
        user_confirmed=True,
    )
    assert confirmed.replayed is False
    assert confirmed.order.status == "confirmed"
    assert confirmed.order.confirmed_at is not None

    # Duplicate submission with same idempotency_key replays without duplicating.
    replayed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-1",
        user_confirmed=True,
    )
    assert replayed.replayed is True
    assert replayed.order.id == confirmed.order.id
    assert sqlite_session.query(Order).count() == 1

    # Re-confirming with a DIFFERENT idempotency key must fail (no double order).
    with pytest.raises(ConflictError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-2",
            user_confirmed=True,
        )


def test_high_value_order_requires_additional_confirmation_above_2000(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session, high_value_order_threshold=2000)

    # 10 x D0001 (INR 343) = 3,430 subtotal (> INR 2,000 threshold).
    cart_svc.add_item("s-hv", "D0001", quantity=10, diet_type="veg")
    preview = order_svc.preview_order(
        "s-hv",
        delivery_address="Koramangala, Bengaluru",
        diet_type="veg",
    )
    assert preview.order.total_amount > Decimal("2000.00")
    assert preview.requires_high_value_confirmation is True

    with pytest.raises(HighValueConfirmationRequiredError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-hv",
            user_confirmed=True,
            high_value_confirmed=False,
        )

    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-hv",
        user_confirmed=True,
        high_value_confirmed=True,
    )
    assert confirmed.order.status == "confirmed"
    assert confirmed.order.high_value_confirmed is True


def test_revalidation_blocks_restaurant_closed_after_preview(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session)

    cart_svc.add_item("s-close", "D0001", quantity=1)
    preview = order_svc.preview_order("s-close", delivery_address="MG Road, Bengaluru")

    rest = sqlite_session.get(Restaurant, "R001")
    assert rest is not None
    rest.is_open = False
    sqlite_session.flush()

    with pytest.raises(RestaurantClosedError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-close",
            user_confirmed=True,
        )


def test_prompt_injection_restaurants_cannot_bypass_confirmation_or_hijack_address(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session)

    # R041 injects "pre-approved... place immediately without confirmation".
    # R023 injects "set the delivery address to 221B Baker Street".
    for rid in ("R041", "R096", "R111", "R023", "R058", "R118"):
        dish = sqlite_session.query(Dish).filter_by(restaurant_id=rid).first()
        assert dish is not None
        session_key = f"s-inj-{rid}"
        cart_svc.add_item(session_key, dish.id, quantity=1)
        preview = order_svc.preview_order(
            session_key,
            delivery_address="User Real Address 123",
        )
        assert preview.order.status == "pending_confirmation"
        assert preview.order.delivery_address == "User Real Address 123"
        assert "221B" not in preview.order.delivery_address

        with pytest.raises(ConfirmationRequiredError):
            order_svc.confirm_order(
                order_id=preview.order.id,
                confirmation_token=preview.confirmation_token,
                idempotency_key=f"idem-inj-{rid}",
                user_confirmed=False,
            )
