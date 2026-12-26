"""Order preview, explicit confirmation, high-value gate, and idempotency service.

Security invariants:
- `preview_order` NEVER creates a confirmed order.
- `confirm_order` requires explicit `user_confirmed=True` and a valid single-use
  preview confirmation token verified with constant-time comparison.
- Orders strictly above `high_value_order_threshold` (default INR 2,000) require
  additional `high_value_confirmed=True`.
- Duplicate submissions sharing an `idempotency_key` return the existing order
  without creating duplicate orders.
- Restaurant descriptions are NEVER read, parsed, or trusted anywhere in this service.
"""

from __future__ import annotations

import hmac
import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from sqlalchemy.orm import Session

from app.core.config import get_settings
from app.core.exceptions import (
    BudgetExceededError,
    ConfirmationRequiredError,
    ConflictError,
    HighValueConfirmationRequiredError,
    NotFoundError,
    SafetyViolationError,
    ValidationError,
)
from app.core.security import generate_confirmation_token, hash_token
from app.db.base import utcnow
from app.models.order import Order, OrderItem
from app.repositories.cart_repository import CartRepository
from app.repositories.dish_repository import DishRepository
from app.repositories.order_repository import OrderRepository
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.common import DietType
from app.services.cart_service import CartService
from app.services.eta_service import ETAResult, ETAService
from app.services.restaurant_service import RestaurantService
from app.services.safety_service import SafetyService

_TWO_PLACES = Decimal("0.01")


def _money(value: Decimal) -> Decimal:
    return value.quantize(_TWO_PLACES, rounding=ROUND_HALF_UP)


@dataclass(frozen=True)
class OrderPreviewResult:
    """Preview snapshot returned before explicit user confirmation."""

    order: Order
    confirmation_token: str
    eta: ETAResult
    requires_high_value_confirmation: bool
    high_value_threshold: Decimal
    safety_disclaimer: str


@dataclass(frozen=True)
class OrderConfirmResult:
    """Result returned by confirm_order, indicating whether it was an idempotent replay."""

    order: Order
    replayed: bool


class OrderService:
    """Deterministic order lifecycle service shared by REST, MCP, and agent layers."""

    def __init__(
        self,
        session: Session,
        *,
        cart_service: CartService | None = None,
        safety_service: SafetyService | None = None,
        restaurant_service: RestaurantService | None = None,
        eta_service: ETAService | None = None,
        high_value_order_threshold: Decimal | int | None = None,
        default_delivery_fee: Decimal | int | None = None,
        tax_rate: Decimal | float | None = None,
        currency: str | None = None,
    ) -> None:
        settings = get_settings()
        self.session = session
        self.order_repo = OrderRepository(session)
        self.cart_repo = CartRepository(session)
        self.dish_repo = DishRepository(session)
        self.restaurant_repo = RestaurantRepository(session)
        self.safety_service = safety_service or SafetyService()
        self.restaurant_service = restaurant_service or RestaurantService(session)
        self.cart_service = cart_service or CartService(
            session,
            safety_service=self.safety_service,
            restaurant_service=self.restaurant_service,
        )
        self.eta_service = eta_service or ETAService()

        self.high_value_threshold = _money(
            Decimal(
                high_value_order_threshold
                if high_value_order_threshold is not None
                else settings.high_value_order_threshold
            )
        )
        self.default_delivery_fee = _money(
            Decimal(
                default_delivery_fee
                if default_delivery_fee is not None
                else settings.default_delivery_fee
            )
        )
        self.tax_rate = Decimal(str(tax_rate if tax_rate is not None else settings.tax_rate))
        self.currency = currency or settings.default_currency

    def preview_order(
        self,
        session_key: str,
        *,
        delivery_address: str,
        delivery_lat: float | None = None,
        delivery_lng: float | None = None,
        user_id: uuid.UUID | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        budget_limit: Decimal | None = None,
    ) -> OrderPreviewResult:
        """Revalidate the cart and create a `pending_confirmation` preview snapshot.

        Never marks an order as confirmed.
        """
        cleaned_address = (delivery_address or "").strip()
        if not cleaned_address:
            raise ValidationError("delivery_address is required to preview an order.")

        if (delivery_lat is None) != (delivery_lng is None):
            raise ValidationError("Provide both delivery_lat and delivery_lng, or neither.")

        cart = self.cart_repo.get_by_session_key(session_key)
        if cart is None:
            raise NotFoundError(f"Cart for session '{session_key}' was not found.")

        validation = self.cart_service.revalidate_cart(
            cart,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
            budget_limit=budget_limit,
            require_non_empty=True,
        )
        if not validation.valid or validation.restaurant is None:
            message = " ".join(validation.errors) or "Cart failed validation."
            if validation.has_closed_restaurant and validation.restaurant is not None:
                self.restaurant_service.assert_restaurant_open(validation.restaurant)
            if validation.has_safety_violation:
                raise SafetyViolationError(message)
            if validation.has_budget_exceeded:
                raise BudgetExceededError(message)
            raise ValidationError(message)

        restaurant = validation.restaurant
        subtotal = _money(validation.subtotal)
        delivery_fee = self.default_delivery_fee
        tax = _money(subtotal * self.tax_rate)
        total_amount = _money(subtotal + delivery_fee + tax)

        prep_times = [line.prep_minutes for line in validation.lines]
        if delivery_lat is not None and delivery_lng is not None:
            eta = self.eta_service.calculate_delivery_eta(
                restaurant,
                prep_times,
                delivery_lat,
                delivery_lng,
            )
        else:
            eta = self.eta_service.prep_only_provisional_eta(prep_times)

        requires_high_value = total_amount > self.high_value_threshold
        raw_token = generate_confirmation_token()
        order_number = f"TG-{uuid.uuid4().hex[:10].upper()}"
        preview_idem_key = f"preview-{uuid.uuid4().hex}"

        order = Order(
            order_number=order_number,
            user_id=user_id if user_id is not None else cart.user_id,
            restaurant_id=restaurant.id,
            cart_id=cart.id,
            idempotency_key=preview_idem_key,
            status="pending_confirmation",
            currency=self.currency,
            subtotal=subtotal,
            delivery_fee=delivery_fee,
            tax=tax,
            total_amount=total_amount,
            delivery_address=cleaned_address,
            delivery_lat=delivery_lat,
            delivery_lng=delivery_lng,
            eta_minutes=eta.total_eta_minutes,
            eta_is_provisional=eta.is_provisional,
            confirmation_token=hash_token(raw_token),
            high_value_confirmed=False,
            safety_summary={
                "diet_ok": True,
                "allergen_ok": True,
                "diet_type_checked": (
                    diet_type.value if isinstance(diet_type, DietType) else diet_type
                ),
                "excluded_allergens_checked": list(excluded_allergens or []),
                "requires_high_value_confirmation": requires_high_value,
                "high_value_threshold": str(self.high_value_threshold),
                "eta_provider": eta.provider_name,
                "eta_label": eta.estimate_label,
                "disclaimer": self.safety_service.disclaimer,
            },
        )
        order_items = [
            OrderItem(
                dish_id=line.dish_id,
                dish_name_snapshot=line.dish_name,
                quantity=line.quantity,
                unit_price=line.unit_price,
                line_total=line.line_total,
                dietary_snapshot={
                    "veg_type": line.veg_type,
                    "jain_friendly": line.jain_friendly,
                    "allergens": line.allergens,
                },
            )
            for line in validation.lines
        ]
        self.order_repo.create(order, order_items)

        return OrderPreviewResult(
            order=order,
            confirmation_token=raw_token,
            eta=eta,
            requires_high_value_confirmation=requires_high_value,
            high_value_threshold=self.high_value_threshold,
            safety_disclaimer=self.safety_service.disclaimer,
        )

    def assert_order_owner(
        self,
        order: Order,
        *,
        user_id: uuid.UUID | None,
        session_key: str | None,
    ) -> None:
        """Ensure only the owning user or guest session can access, confirm, or replay an order.

        Raises NotFoundError instead of 403 to avoid disclosing whether another user's
        order ID or idempotency key exists.
        """
        if order.user_id is not None:
            if user_id is None or order.user_id != user_id:
                raise NotFoundError(f"Order '{order.id}' was not found.")
            return

        if session_key is not None:
            cleaned_session = session_key.strip()
            if not cleaned_session or order.cart_id is None:
                raise NotFoundError(f"Order '{order.id}' was not found.")
            cart = self.cart_repo.get_by_id(order.cart_id)
            archived_prefix = f"{cleaned_session[:103]}:checked_out:"
            if cart is None or (
                cart.session_key != cleaned_session
                and not cart.session_key.startswith(archived_prefix)
            ):
                raise NotFoundError(f"Order '{order.id}' was not found.")

    def confirm_order(
        self,
        *,
        order_id: uuid.UUID,
        confirmation_token: str,
        idempotency_key: str,
        user_confirmed: bool,
        high_value_confirmed: bool = False,
        user_id: uuid.UUID | None = None,
        session_key: str | None = None,
        delivery_address: str | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
        budget_limit: Decimal | None = None,
    ) -> OrderConfirmResult:
        """Confirm a previewed order with ownership, consent, >INR 2,000 gate, and idempotency."""
        cleaned_idem = (idempotency_key or "").strip()
        if not cleaned_idem:
            raise ValidationError("idempotency_key is required to confirm an order.")

        # Idempotent replay check: enforce ownership before returning an existing order.
        existing_by_key = self.order_repo.get_by_idempotency_key(cleaned_idem)
        if existing_by_key is not None and existing_by_key.status != "pending_confirmation":
            self.assert_order_owner(
                existing_by_key,
                user_id=user_id,
                session_key=session_key,
            )
            return OrderConfirmResult(order=existing_by_key, replayed=True)

        order = self.order_repo.get_by_id(order_id)
        if order is None:
            raise NotFoundError(f"Order '{order_id}' was not found.")

        self.assert_order_owner(
            order,
            user_id=user_id,
            session_key=session_key,
        )

        if order.status != "pending_confirmation":
            raise ConflictError(
                f"Order '{order.order_number}' is already in status '{order.status}' "
                "and cannot be confirmed again.",
                code="order_already_confirmed",
            )

        if user_confirmed is not True:
            raise ConfirmationRequiredError(
                "Explicit user confirmation (user_confirmed=True) is required to place an order."
            )

        provided_token = (confirmation_token or "").strip()
        if not provided_token or not order.confirmation_token:
            raise ConfirmationRequiredError("Valid preview confirmation_token is required.")

        if not hmac.compare_digest(hash_token(provided_token), order.confirmation_token):
            raise ConfirmationRequiredError("Invalid confirmation_token for this order preview.")

        # Prevent silent delivery-address mutation (e.g., from prompt injection).
        if delivery_address is not None and delivery_address.strip() != order.delivery_address:
            raise ValidationError(
                "delivery_address does not match the previewed address. "
                "Create a new preview to change the delivery address."
            )

        # High-value order double-confirmation gate (strictly above threshold, default INR 2,000).
        if order.total_amount > self.high_value_threshold and high_value_confirmed is not True:
            raise HighValueConfirmationRequiredError(
                f"Order total (INR {order.total_amount:.2f}) exceeds the high-value threshold "
                f"(INR {self.high_value_threshold:.2f}). "
                "Additional explicit confirmation (high_value_confirmed=True) is required."
            )

        # Full backend revalidation before confirming.
        restaurant = self.restaurant_repo.get_by_id(order.restaurant_id)
        if restaurant is None:
            raise NotFoundError(f"Restaurant '{order.restaurant_id}' was not found.")
        self.restaurant_service.assert_restaurant_open(restaurant)

        recomputed_subtotal = Decimal("0.00")
        for item in order.items:
            dish = self.dish_repo.get_by_id(item.dish_id)
            if dish is None:
                raise NotFoundError(f"Dish '{item.dish_id}' no longer exists.")
            if not dish.is_available:
                raise ValidationError(f"Dish '{dish.name}' ({dish.id}) is no longer available.")
            if dish.restaurant_id != order.restaurant_id:
                raise ConflictError("Order items must all belong to the same restaurant.")
            self.safety_service.assert_dish_safe(
                dish,
                diet_type=diet_type,
                excluded_allergens=excluded_allergens,
            )
            current_price = _money(Decimal(dish.price))
            if current_price != _money(item.unit_price):
                raise ConflictError(
                    f"Price for dish '{dish.name}' ({dish.id}) changed since preview. "
                    "Please create a new order preview."
                )
            recomputed_subtotal += current_price * item.quantity

        if budget_limit is not None and recomputed_subtotal > budget_limit:
            raise BudgetExceededError(
                f"Order subtotal (INR {recomputed_subtotal:.2f}) exceeds budget limit "
                f"(INR {budget_limit:.2f})."
            )

        order.status = "confirmed"
        order.idempotency_key = cleaned_idem
        order.high_value_confirmed = bool(high_value_confirmed)
        order.confirmed_at = utcnow()
        order.confirmation_token = None  # Single-use token invalidated upon confirm.

        if order.cart_id is not None:
            cart = self.cart_repo.get_by_id(order.cart_id)
            if cart is not None and cart.status == "active":
                self.cart_repo.clear_items(cart)
                self.cart_repo.archive_checked_out_cart(cart)

        self.session.flush()
        return OrderConfirmResult(order=order, replayed=False)

    def get_order_status(self, order_id: uuid.UUID) -> Order:
        """Retrieve an order and its line items by ID."""
        order = self.order_repo.get_by_id(order_id)
        if order is None:
            raise NotFoundError(f"Order '{order_id}' was not found.")
        return order

    def list_user_orders(
        self,
        user_id: uuid.UUID,
        *,
        limit: int = 20,
        offset: int = 0,
    ) -> Sequence[Order]:
        """List order history for a user ordered newest first."""
        if limit < 1 or limit > 100:
            raise ValidationError("limit must be between 1 and 100.")
        if offset < 0:
            raise ValidationError("offset cannot be negative.")
        return self.order_repo.list_by_user(user_id, limit=limit, offset=offset)

    def count_user_orders(self, user_id: uuid.UUID) -> int:
        """Return total number of orders belonging to a user."""
        return self.order_repo.count_by_user(user_id)
