"""Unit tests for SQLAlchemy 2.0 ORM models, constraints, and PostgreSQL DDL compilation."""

from __future__ import annotations

from decimal import Decimal

import pytest
from sqlalchemy import inspect
from sqlalchemy.dialects import postgresql
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from sqlalchemy.schema import CreateTable

import app.models  # noqa: F401
from app.db.base import Base
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.order import Order, OrderItem
from app.models.restaurant import Restaurant
from app.models.user import User, UserAllergenPreference, UserDietaryProfile

pytestmark = pytest.mark.unit


EXPECTED_TABLES = {
    "restaurants",
    "dishes",
    "users",
    "user_dietary_profiles",
    "user_allergen_preferences",
    "carts",
    "cart_items",
    "orders",
    "order_items",
}


def test_all_expected_tables_registered_and_created(sqlite_session: Session) -> None:
    assert EXPECTED_TABLES.issubset(set(Base.metadata.tables.keys()))
    inspector = inspect(sqlite_session.bind)
    assert EXPECTED_TABLES.issubset(set(inspector.get_table_names()))


def test_postgresql_ddl_compiles_native_jsonb_and_uuid() -> None:
    pg_dialect = postgresql.dialect()
    dishes_ddl = str(CreateTable(Dish.__table__).compile(dialect=pg_dialect))
    orders_ddl = str(CreateTable(Order.__table__).compile(dialect=pg_dialect))
    users_ddl = str(CreateTable(User.__table__).compile(dialect=pg_dialect))

    assert "JSONB" in dishes_ddl
    assert "spice_level >= 0 AND spice_level <= 5" in dishes_ddl
    assert "JSONB" in orders_ddl
    assert "UUID" in users_ddl
    assert "TIMESTAMP WITH TIME ZONE" in orders_ddl


def test_dish_allows_spice_level_zero_and_rejects_out_of_range(sqlite_session: Session) -> None:
    rest = Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="South Indian favourites in Bengaluru, cooked fresh.",
        lat=13.04221,
        lng=77.61355,
        rating=4.7,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    sqlite_session.add(rest)
    sqlite_session.flush()

    mild_dish = Dish(
        id="D0013",
        restaurant_id="R001",
        name="Idli Sambar (Regular)",
        veg_type="veg",
        jain_friendly=True,
        spice_level=0,
        allergens=[],
        price=286,
        prep_minutes=12,
        rating=4.2,
    )
    sqlite_session.add(mild_dish)
    sqlite_session.commit()
    assert sqlite_session.get(Dish, "D0013") is not None

    bad_spice = Dish(
        id="D9999",
        restaurant_id="R001",
        name="Too Spicy",
        veg_type="veg",
        jain_friendly=False,
        spice_level=6,
        allergens=[],
        price=100,
        prep_minutes=10,
        rating=4.0,
    )
    sqlite_session.add(bad_spice)
    with pytest.raises(IntegrityError):
        sqlite_session.flush()
    sqlite_session.rollback()


def test_restaurant_price_band_allows_1_to_4_and_rejects_invalid(sqlite_session: Session) -> None:
    rest_band_4 = Restaurant(
        id="R999",
        name="Fine Dining",
        city="Mumbai",
        cuisine="North Indian",
        description="Test",
        lat=19.0,
        lng=72.8,
        rating=4.5,
        open_hours="12:00-23:00",
        is_open=True,
        price_band=4,
    )
    sqlite_session.add(rest_band_4)
    sqlite_session.flush()

    bad_rest = Restaurant(
        id="R998",
        name="Invalid Band",
        city="Mumbai",
        cuisine="North Indian",
        description="Test",
        lat=19.0,
        lng=72.8,
        rating=4.5,
        open_hours="12:00-23:00",
        is_open=True,
        price_band=5,
    )
    sqlite_session.add(bad_rest)
    with pytest.raises(IntegrityError):
        sqlite_session.flush()
    sqlite_session.rollback()


def test_foreign_keys_and_unique_constraints_enforced(sqlite_session: Session) -> None:
    user = User(email="alice@example.com", full_name="Alice")
    sqlite_session.add(user)
    sqlite_session.flush()

    profile = UserDietaryProfile(user_id=user.id, diet_type="jain", max_spice_level=2)
    allergen = UserAllergenPreference(user_id=user.id, allergen="peanut", severity="strict")
    sqlite_session.add_all([profile, allergen])
    sqlite_session.flush()

    # Duplicate allergen for same user must fail.
    sqlite_session.add(
        UserAllergenPreference(user_id=user.id, allergen="peanut", severity="avoid")
    )
    with pytest.raises(IntegrityError):
        sqlite_session.flush()
    sqlite_session.rollback()

    # Dish referencing non-existent restaurant must fail FK check.
    sqlite_session.add(
        Dish(
            id="D9001",
            restaurant_id="R404",
            name="Ghost Dish",
            veg_type="veg",
            jain_friendly=False,
            spice_level=1,
            allergens=[],
            price=100,
            prep_minutes=15,
            rating=4.0,
        )
    )
    with pytest.raises(IntegrityError):
        sqlite_session.flush()
    sqlite_session.rollback()


def test_cart_and_order_relationships(sqlite_session: Session) -> None:
    rest = Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="South Indian favourites in Bengaluru, cooked fresh.",
        lat=13.04221,
        lng=77.61355,
        rating=4.7,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )
    dish = Dish(
        id="D0001",
        restaurant_id="R001",
        name="Mysore Masala Dosa",
        veg_type="veg",
        jain_friendly=False,
        spice_level=4,
        allergens=[],
        price=343,
        prep_minutes=10,
        rating=4.1,
    )
    user = User(email="bob@example.com", full_name="Bob")
    sqlite_session.add_all([rest, dish, user])
    sqlite_session.flush()

    cart = Cart(user_id=user.id, session_key="sess-1", restaurant_id="R001", status="active")
    sqlite_session.add(cart)
    sqlite_session.flush()

    sqlite_session.add(
        CartItem(
            cart_id=cart.id,
            dish_id="D0001",
            quantity=2,
            unit_price_snapshot=Decimal("343.00"),
        )
    )
    order = Order(
        order_number="TG-0001",
        user_id=user.id,
        restaurant_id="R001",
        cart_id=cart.id,
        idempotency_key="idem-0001",
        status="pending_confirmation",
        subtotal=Decimal("686.00"),
        delivery_fee=Decimal("40.00"),
        tax=Decimal("34.30"),
        total_amount=Decimal("760.30"),
        delivery_address="Indiranagar, Bengaluru",
        eta_minutes=25,
        eta_is_provisional=True,
        safety_summary={"diet_ok": True},
    )
    order.items.append(
        OrderItem(
            dish_id="D0001",
            dish_name_snapshot="Mysore Masala Dosa",
            quantity=2,
            unit_price=Decimal("343.00"),
            line_total=Decimal("686.00"),
            dietary_snapshot={"veg_type": "veg", "jain_friendly": False, "allergens": []},
        )
    )
    sqlite_session.add(order)
    sqlite_session.commit()

    assert sqlite_session.get(Order, order.id) is not None
    assert len(sqlite_session.get(Order, order.id).items) == 1
