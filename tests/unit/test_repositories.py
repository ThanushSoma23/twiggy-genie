"""Unit tests for repository CRUD methods on isolated SQLite."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy.orm import Session

from app.models.order import Order, OrderItem
from app.models.restaurant import Restaurant
from app.repositories.cart_repository import CartRepository
from app.repositories.dish_repository import DishRepository
from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.repositories.user_repository import UserRepository

pytestmark = pytest.mark.unit


def _seed_minimal(session: Session) -> None:
    session.add(
        Restaurant(
            id="R001",
            name="Chaat Hub 1",
            city="Bengaluru",
            cuisine="South Indian",
            description="Fresh South Indian.",
            lat=13.04,
            lng=77.61,
            rating=4.7,
            open_hours="10:00-23:00",
            is_open=True,
            price_band=2,
        )
    )
    session.flush()
    DishRepository(session).upsert_many(
        [
            {
                "id": "D0001",
                "restaurant_id": "R001",
                "name": "Mysore Masala Dosa",
                "veg_type": "veg",
                "jain_friendly": False,
                "spice_level": 4,
                "allergens": [],
                "price": 343,
                "prep_minutes": 10,
                "rating": 4.1,
                "is_available": True,
            },
            {
                "id": "D0013",
                "restaurant_id": "R001",
                "name": "Idli Sambar (Regular)",
                "veg_type": "veg",
                "jain_friendly": True,
                "spice_level": 0,
                "allergens": [],
                "price": 286,
                "prep_minutes": 12,
                "rating": 4.2,
                "is_available": True,
            },
        ]
    )
    session.commit()


def test_user_cart_order_repositories(sqlite_session: Session) -> None:
    _seed_minimal(sqlite_session)
    u_repo = UserRepository(sqlite_session)
    c_repo = CartRepository(sqlite_session)
    o_repo = OrderRepository(sqlite_session)
    r_repo = RestaurantRepository(sqlite_session)

    assert r_repo.get_by_id("R001") is not None

    user = u_repo.create(email="Tester@Example.com", full_name="Tester", default_city="Bengaluru")
    u_repo.upsert_dietary_profile(user.id, diet_type="jain", max_spice_level=2)
    u_repo.replace_allergens(
        user.id,
        [("Peanut", "strict"), ("peanut", "strict"), ("dairy", "avoid")],
    )
    sqlite_session.commit()

    loaded = u_repo.get_by_email("tester@example.com")
    assert loaded is not None
    assert loaded.dietary_profile is not None
    assert loaded.dietary_profile.diet_type == "jain"
    assert [a.allergen for a in loaded.allergen_preferences] == ["dairy", "peanut"]

    cart = c_repo.get_or_create_by_session("session-abc", user_id=user.id)
    cart.restaurant_id = "R001"
    item = c_repo.upsert_item(
        cart,
        dish_id="D0013",
        quantity=1,
        unit_price_snapshot=Decimal("286.00"),
    )
    item_updated = c_repo.upsert_item(
        cart,
        dish_id="D0013",
        quantity=2,
        unit_price_snapshot=Decimal("286.00"),
    )
    assert item.id == item_updated.id
    assert item_updated.quantity == 2
    sqlite_session.commit()

    order = Order(
        order_number="TG-1001",
        user_id=user.id,
        restaurant_id="R001",
        cart_id=cart.id,
        idempotency_key="idem-key-1001",
        status="confirmed",
        subtotal=Decimal("572.00"),
        delivery_fee=Decimal("40.00"),
        tax=Decimal("28.60"),
        total_amount=Decimal("640.60"),
        delivery_address="MG Road, Bengaluru",
    )
    o_repo.create(
        order,
        [
            OrderItem(
                dish_id="D0013",
                dish_name_snapshot="Idli Sambar (Regular)",
                quantity=2,
                unit_price=Decimal("286.00"),
                line_total=Decimal("572.00"),
                dietary_snapshot={"veg_type": "veg", "jain_friendly": True, "allergens": []},
            )
        ],
    )
    sqlite_session.commit()

    assert o_repo.get_by_idempotency_key("idem-key-1001") is not None
    history = o_repo.list_by_user(user.id)
    assert len(history) == 1
    assert history[0].order_number == "TG-1001"

    c_repo.clear_items(cart)
    sqlite_session.commit()
    refreshed = c_repo.get_by_session_key("session-abc")
    assert refreshed is not None
    assert refreshed.items == []
    assert refreshed.restaurant_id is None
