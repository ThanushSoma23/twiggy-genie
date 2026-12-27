"""Shopping cart service enforcing single-restaurant, open-status, safety, and budget rules."""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.core.exceptions import (
    BudgetExceededError,
    ConflictError,
    NotFoundError,
    ValidationError,
)
from app.models.cart import Cart, CartItem
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.repositories.cart_repository import CartRepository
from app.repositories.dish_repository import DishRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.common import DietType
from app.services.restaurant_service import RestaurantService
from app.services.safety_service import SafetyService

MAX_ITEM_QUANTITY = 50


@dataclass(frozen=True)
class CartLineSummary:
    """Validated line item snapshot for cart, preview, and order workflows."""

    dish_id: str
    dish_name: str
    restaurant_id: str
    quantity: int
    unit_price: Decimal
    line_total: Decimal
    prep_minutes: int
    veg_type: str
    jain_friendly: bool
    allergens: list[str]


@dataclass(frozen=True)
class CartValidationReport:
    """Outcome of full cart revalidation."""

    valid: bool
    restaurant: Restaurant | None
    restaurants: list[Restaurant] = field(default_factory=list)
    restaurant_ids: list[str] = field(default_factory=list)
    lines: list[CartLineSummary] = field(default_factory=list)
    subtotal: Decimal = Decimal("0.00")
    item_count: int = 0
    errors: list[str] = field(default_factory=list)
    has_closed_restaurant: bool = False
    has_safety_violation: bool = False
    has_budget_exceeded: bool = False
    safety_disclaimer: str = ""


class CartService:
    """Deterministic cart mutation and revalidation logic."""

    def __init__(
        self,
        session: Session,
        *,
        safety_service: SafetyService | None = None,
        restaurant_service: RestaurantService | None = None,
        max_item_quantity: int = MAX_ITEM_QUANTITY,
    ) -> None:
        self.session = session
        self.cart_repo = CartRepository(session)
        self.dish_repo = DishRepository(session)
        self.restaurant_repo = RestaurantRepository(session)
        self.safety_service = safety_service or SafetyService()
        self.restaurant_service = restaurant_service or RestaurantService(session)
        self.max_item_quantity = max_item_quantity

    def _validate_quantity(self, quantity: int) -> None:
        if quantity < 1:
            raise ValidationError("quantity must be at least 1. Use remove_item to delete an item.")
        if quantity > self.max_item_quantity:
            raise ValidationError(
                f"quantity cannot exceed {self.max_item_quantity} per dish line."
            )

    def _validate_budget(self, subtotal: Decimal, budget_limit: Decimal | None) -> None:
        if budget_limit is not None:
            if budget_limit <= 0:
                raise ValidationError("budget_limit must be greater than zero.")
            if subtotal > budget_limit:
                raise BudgetExceededError(
                    f"Cart subtotal (INR {subtotal:.2f}) exceeds budget limit "
                    f"(INR {budget_limit:.2f})."
                )

    def _require_available_dish(self, dish_id: str) -> tuple[Dish, Restaurant]:
        cleaned_id = dish_id.strip()
        dish = self.dish_repo.get_by_id(cleaned_id)
        if dish is None:
            raise NotFoundError(f"Dish '{cleaned_id}' was not found.")
        if not dish.is_available:
            raise ValidationError(f"Dish '{dish.name}' ({dish.id}) is currently unavailable.")
        restaurant = self.restaurant_repo.get_by_id(dish.restaurant_id)
        if restaurant is None:
            raise NotFoundError(f"Restaurant '{dish.restaurant_id}' was not found.")
        self.restaurant_service.assert_restaurant_open(restaurant)
        return dish, restaurant

    def _projected_subtotal(
        self,
        cart: Cart,
        *,
        target_dish_id: str,
        target_quantity: int,
        target_unit_price: Decimal,
    ) -> Decimal:
        total = Decimal("0.00")
        seen_target = False
        for item in cart.items:
            if item.dish_id == target_dish_id:
                total += target_unit_price * target_quantity
                seen_target = True
            else:
                dish = self.dish_repo.get_by_id(item.dish_id)
                unit_price = Decimal(dish.price) if dish is not None else item.unit_price_snapshot
                total += unit_price * item.quantity
        if not seen_target:
            total += target_unit_price * target_quantity
        return total

    def get_cart(
        self,
        session_key: str,
        *,
        user_id: uuid.UUID | None = None,
    ) -> Cart:
        """Retrieve the session's cart, creating an empty active cart if needed."""
        cart = self.cart_repo.get_or_create_by_session(session_key, user_id=user_id)
        self.session.refresh(cart, ["items"])
        return cart

    def set_budget_limit(
        self,
        session_key: str,
        budget_limit: Decimal | None,
        *,
        user_id: uuid.UUID | None = None,
    ) -> Cart:
        """Set or clear the cart's budget limit."""
        if budget_limit is not None and budget_limit <= 0:
            raise ValidationError("budget_limit must be greater than zero.")
        cart = self.get_cart(session_key, user_id=user_id)
        if budget_limit is not None:
            subtotal = sum(
                (item.unit_price_snapshot * item.quantity for item in cart.items),
                start=Decimal("0.00"),
            )
            self._validate_budget(subtotal, budget_limit)
        cart.budget_limit = budget_limit
        self.session.flush()
        return cart

    def add_item(
        self,
        session_key: str,
        dish_id: str,
        quantity: int = 1,
        *,
        user_id: uuid.UUID | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        budget_limit: Decimal | None = None,
        additive: bool = True,
    ) -> Cart:
        """Add a dish to the cart with open, single-restaurant, safety, and budget checks."""
        self._validate_quantity(quantity)
        cart = self.get_cart(session_key, user_id=user_id)

        if cart.status != "active":
            raise ConflictError("Cart is already checked out and cannot be modified.")

        dish, _ = self._require_available_dish(dish_id)

        # Deterministic dietary and allergen validation.
        self.safety_service.assert_dish_safe(
            dish,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )

        existing = self.cart_repo.get_item(cart.id, dish.id)
        new_quantity = (existing.quantity + quantity) if (existing and additive) else quantity
        self._validate_quantity(new_quantity)

        effective_budget = budget_limit if budget_limit is not None else cart.budget_limit
        unit_price = Decimal(dish.price)
        projected = self._projected_subtotal(
            cart,
            target_dish_id=dish.id,
            target_quantity=new_quantity,
            target_unit_price=unit_price,
        )
        self._validate_budget(projected, effective_budget)

        if budget_limit is not None:
            cart.budget_limit = budget_limit
        self.cart_repo.upsert_item(
            cart,
            dish_id=dish.id,
            quantity=new_quantity,
            unit_price_snapshot=unit_price,
        )
        self.session.expire(cart, ["items"])
        self.session.refresh(cart, ["items"])
        self._sync_cart_restaurant_id(cart)
        return cart

    def _sync_cart_restaurant_id(self, cart: Cart) -> None:
        """Keep Cart.restaurant_id set when all items share one restaurant, else None."""
        seen: set[str] = set()
        for item in cart.items:
            dish = self.dish_repo.get_by_id(item.dish_id)
            if dish is not None:
                seen.add(dish.restaurant_id)
        cart.restaurant_id = next(iter(seen)) if len(seen) == 1 else None
        self.session.flush()

    def update_item(
        self,
        session_key: str,
        dish_id: str,
        quantity: int,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        budget_limit: Decimal | None = None,
    ) -> Cart:
        """Set a cart item's exact quantity with full revalidation."""
        self._validate_quantity(quantity)
        cart = self.cart_repo.get_by_session_key(session_key)
        if cart is None:
            raise NotFoundError(f"Cart for session '{session_key}' was not found.")
        if cart.status != "active":
            raise ConflictError("Cart is already checked out and cannot be modified.")

        cleaned_id = dish_id.strip()
        item = self.cart_repo.get_item(cart.id, cleaned_id)
        if item is None:
            raise NotFoundError(f"Dish '{cleaned_id}' is not in the cart.")

        dish, _ = self._require_available_dish(cleaned_id)
        self.safety_service.assert_dish_safe(
            dish,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
        )

        effective_budget = budget_limit if budget_limit is not None else cart.budget_limit
        unit_price = Decimal(dish.price)
        projected = self._projected_subtotal(
            cart,
            target_dish_id=dish.id,
            target_quantity=quantity,
            target_unit_price=unit_price,
        )
        self._validate_budget(projected, effective_budget)

        if budget_limit is not None:
            cart.budget_limit = budget_limit
        self.cart_repo.upsert_item(
            cart,
            dish_id=dish.id,
            quantity=quantity,
            unit_price_snapshot=unit_price,
        )
        self.session.expire(cart, ["items"])
        self.session.refresh(cart, ["items"])
        return cart

    def remove_item(self, session_key: str, dish_id: str) -> Cart:
        """Remove a dish from the cart and reset restaurant lock if the cart becomes empty."""
        cart = self.cart_repo.get_by_session_key(session_key)
        if cart is None:
            raise NotFoundError(f"Cart for session '{session_key}' was not found.")
        if cart.status != "active":
            raise ConflictError("Cart is already checked out and cannot be modified.")

        cleaned_id = dish_id.strip()
        item: CartItem | None = self.cart_repo.get_item(cart.id, cleaned_id)
        if item is None:
            raise NotFoundError(f"Dish '{cleaned_id}' is not in the cart.")

        self.cart_repo.remove_item(item)
        self.session.expire(cart, ["items"])
        self.session.refresh(cart, ["items"])
        self._sync_cart_restaurant_id(cart)
        return cart

    def clear_cart(self, session_key: str) -> Cart:
        """Remove all items from the cart and clear its restaurant lock."""
        cart = self.get_cart(session_key)
        self.cart_repo.clear_items(cart)
        self.session.refresh(cart, ["items"])
        return cart

    def revalidate_cart(
        self,
        cart: Cart,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        budget_limit: Decimal | None = None,
        require_non_empty: bool = True,
    ) -> CartValidationReport:
        """Revalidate all items, restaurant open status, safety constraints, and budget."""
        self.session.refresh(cart, ["items"])
        errors: list[str] = []
        lines: list[CartLineSummary] = []
        subtotal = Decimal("0.00")
        item_count = 0
        has_closed_restaurant = False
        has_safety_violation = False
        has_budget_exceeded = False

        if not cart.items:
            if require_non_empty:
                errors.append("Cart is empty.")
            return CartValidationReport(
                valid=not errors,
                restaurant=None,
                lines=[],
                subtotal=subtotal,
                item_count=0,
                errors=errors,
                safety_disclaimer=self.safety_service.disclaimer,
            )

        seen_restaurants: list[str] = []
        seen_set: set[str] = set()
        for item in cart.items:
            if item.quantity < 1 or item.quantity > self.max_item_quantity:
                errors.append(f"Invalid quantity {item.quantity} for dish '{item.dish_id}'.")
            dish = self.dish_repo.get_by_id(item.dish_id)
            if dish is None:
                errors.append(f"Dish '{item.dish_id}' no longer exists.")
                continue
            if dish.restaurant_id not in seen_set:
                seen_set.add(dish.restaurant_id)
                seen_restaurants.append(dish.restaurant_id)
            if not dish.is_available:
                errors.append(f"Dish '{dish.name}' ({dish.id}) is currently unavailable.")

            safety = self.safety_service.evaluate_dish(
                dish,
                diet_type=diet_type,
                excluded_allergens=excluded_allergens,
            )
            if not safety.allowed:
                has_safety_violation = True
                errors.extend(safety.violations)

            unit_price = Decimal(dish.price)
            line_total = unit_price * item.quantity
            subtotal += line_total
            item_count += item.quantity
            lines.append(
                CartLineSummary(
                    dish_id=dish.id,
                    dish_name=dish.name,
                    restaurant_id=dish.restaurant_id,
                    quantity=item.quantity,
                    unit_price=unit_price,
                    line_total=line_total,
                    prep_minutes=dish.prep_minutes,
                    veg_type=dish.veg_type,
                    jain_friendly=bool(dish.jain_friendly),
                    allergens=list(safety.declared_allergens),
                )
            )

        restaurants: list[Restaurant] = []
        for rid in seen_restaurants:
            rest = self.restaurant_repo.get_by_id(rid)
            if rest is None:
                errors.append(f"Restaurant '{rid}' could not be found.")
                continue
            restaurants.append(rest)
            if not rest.is_open:
                has_closed_restaurant = True
                errors.append(f"Restaurant '{rest.name}' ({rest.id}) is currently closed.")

        single_restaurant: Restaurant | None = restaurants[0] if len(restaurants) == 1 else None

        effective_budget = budget_limit if budget_limit is not None else cart.budget_limit
        if effective_budget is not None and subtotal > effective_budget:
            has_budget_exceeded = True
            errors.append(
                f"Cart subtotal (INR {subtotal:.2f}) exceeds budget limit "
                f"(INR {effective_budget:.2f})."
            )

        return CartValidationReport(
            valid=not errors,
            restaurant=single_restaurant,
            restaurants=restaurants,
            restaurant_ids=seen_restaurants,
            lines=lines,
            subtotal=subtotal,
            item_count=item_count,
            errors=errors,
            has_closed_restaurant=has_closed_restaurant,
            has_safety_violation=has_safety_violation,
            has_budget_exceeded=has_budget_exceeded,
            safety_disclaimer=self.safety_service.disclaimer,
        )
