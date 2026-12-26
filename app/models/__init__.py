"""SQLAlchemy 2.0 ORM models for Twiggy Genie.

Importing `app.models` registers all tables on `Base.metadata` for Alembic.
"""

from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.order import Order, OrderItem
from app.models.restaurant import Restaurant
from app.models.user import User, UserAllergenPreference, UserDietaryProfile

__all__ = [
    "Cart",
    "CartItem",
    "Dish",
    "Order",
    "OrderItem",
    "Restaurant",
    "User",
    "UserAllergenPreference",
    "UserDietaryProfile",
]
