"""Group Celebration Order management reusing existing CartService and OrderService.

Security invariants:
- Every draft group order is strictly owned by `owner_user_id` (derived from verified
  Supabase JWT). Cross-user access raises NotFoundError (404) without disclosing existence.
- Food discovery enforces the existing 10 km delivery radius and recipient city match
  against live database records, plus global allergen exclusions.
- Checkout preview and confirmation delegate directly to `OrderService`, which enforces
  single-use preview tokens, >INR 2,000 high-value confirmation, server-calculated totals,
  atomic validation across every destination order, and idempotent replay.
- Confirmed group orders are permanently persisted in PostgreSQL `orders.safety_summary`
  linked by shared `checkout_group_id` and `group_order_id` — zero schema migration required.
"""

from __future__ import annotations

import threading
import uuid
from collections import OrderedDict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, ValidationError
from app.models.order import Order
from app.schemas.common import DietType
from app.services.cart_service import CartService
from app.services.dish_service import DishSearchResult, DishService
from app.services.order_service import OrderConfirmResult, OrderPreviewResult, OrderService
from app.services.restaurant_service import DEFAULT_NEARBY_RADIUS_KM, RestaurantService
from app.services.safety_service import normalize_allergens


@dataclass
class GroupRecipientRecord:
    id: str
    name: str
    city: str
    address: str
    phone: str = ""
    instructions: str = ""
    lat: float | None = None
    lng: float | None = None
    diet_type: str | None = None
    excluded_allergens: list[str] = field(default_factory=list)


@dataclass
class GroupOrderRecord:
    id: str
    owner_user_id: uuid.UUID
    name: str
    occasion: str
    status: str = "draft"
    active_recipient_id: str | None = None
    recipients: list[GroupRecipientRecord] = field(default_factory=list)
    item_assignments: dict[str, str] = field(default_factory=dict)
    checkout_group_id: str | None = None
    created_at: datetime = field(default_factory=lambda: datetime.now(UTC))
    updated_at: datetime = field(default_factory=lambda: datetime.now(UTC))


class InMemoryGroupOrderStore:
    """Thread-safe, LRU-bounded in-process store for active draft group orders."""

    def __init__(self, *, max_groups: int = 500) -> None:
        self.max_groups = max_groups
        self._lock = threading.Lock()
        self._groups: OrderedDict[str, GroupOrderRecord] = OrderedDict()

    def save(self, record: GroupOrderRecord) -> GroupOrderRecord:
        with self._lock:
            record.updated_at = datetime.now(UTC)
            self._groups[record.id] = record
            self._groups.move_to_end(record.id)
            while len(self._groups) > self.max_groups:
                self._groups.popitem(last=False)
            return record

    def get(self, group_id: str) -> GroupOrderRecord | None:
        with self._lock:
            record = self._groups.get(group_id)
            if record is not None:
                self._groups.move_to_end(group_id)
            return record

    def list_by_owner(self, owner_user_id: uuid.UUID) -> list[GroupOrderRecord]:
        with self._lock:
            return [
                rec for rec in reversed(self._groups.values()) if rec.owner_user_id == owner_user_id
            ]

    def delete(self, group_id: str) -> None:
        with self._lock:
            self._groups.pop(group_id, None)

    def clear(self) -> None:
        with self._lock:
            self._groups.clear()


_GROUP_STORE = InMemoryGroupOrderStore()


def get_group_order_store() -> InMemoryGroupOrderStore:
    return _GROUP_STORE


class GroupOrderService:
    """Domain service coordinating multi-recipient group orders on top of Cart & Order services."""

    def __init__(
        self,
        session: Session,
        *,
        store: InMemoryGroupOrderStore | None = None,
        cart_service: CartService | None = None,
        order_service: OrderService | None = None,
        restaurant_service: RestaurantService | None = None,
        dish_service: DishService | None = None,
    ) -> None:
        self.session = session
        self.store = store or get_group_order_store()
        self.cart_service = cart_service or CartService(session)
        self.order_service = order_service or OrderService(session, cart_service=self.cart_service)
        self.restaurant_service = restaurant_service or RestaurantService(session)
        self.dish_service = dish_service or DishService(session)

    def _require_owned(self, group_id: str, owner_user_id: uuid.UUID) -> GroupOrderRecord:
        cleaned = (group_id or "").strip()
        record = self.store.get(cleaned)
        if record is None or record.owner_user_id != owner_user_id:
            raise NotFoundError(f"Group order '{cleaned}' was not found.")
        return record

    @staticmethod
    def _validate_coords(lat: float | None, lng: float | None) -> None:
        if (lat is None) != (lng is None):
            raise ValidationError("Provide both lat and lng for a recipient, or neither.")

    def create_group(
        self,
        owner_user_id: uuid.UUID,
        *,
        name: str,
        occasion: str = "Celebration",
        recipients: Sequence[dict[str, Any]] = (),
    ) -> GroupOrderRecord:
        cleaned_name = name.strip()
        if not cleaned_name:
            raise ValidationError("Group order name is required.")
        record = GroupOrderRecord(
            id=f"grp-{uuid.uuid4().hex[:12]}",
            owner_user_id=owner_user_id,
            name=cleaned_name,
            occasion=(occasion or "Celebration").strip() or "Celebration",
        )
        for rec_in in recipients:
            lat = rec_in.get("lat")
            lng = rec_in.get("lng")
            self._validate_coords(lat, lng)
            diet_raw = rec_in.get("diet_type")
            diet_val = diet_raw.value if isinstance(diet_raw, DietType) else diet_raw
            recipient = GroupRecipientRecord(
                id=f"rcp-{uuid.uuid4().hex[:8]}",
                name=str(rec_in["name"]).strip(),
                phone=str(rec_in.get("phone") or "").strip(),
                city=str(rec_in["city"]).strip(),
                address=str(rec_in["address"]).strip(),
                instructions=str(rec_in.get("instructions") or "").strip(),
                lat=lat,
                lng=lng,
                diet_type=str(diet_val).strip().lower() if diet_val else None,
                excluded_allergens=normalize_allergens(rec_in.get("excluded_allergens")),
            )
            record.recipients.append(recipient)
        if record.recipients:
            record.active_recipient_id = record.recipients[0].id
        return self.store.save(record)

    def get_group(self, group_id: str, owner_user_id: uuid.UUID) -> GroupOrderRecord:
        return self._require_owned(group_id, owner_user_id)

    def list_drafts(self, owner_user_id: uuid.UUID) -> list[GroupOrderRecord]:
        return [r for r in self.store.list_by_owner(owner_user_id) if r.status == "draft"]

    def list_confirmed_groups(self, owner_user_id: uuid.UUID) -> list[tuple[str, list[Order]]]:
        """Reconstruct permanently persisted group orders from PostgreSQL `orders`."""
        orders = self.order_service.list_user_orders(owner_user_id, limit=100, offset=0)
        by_group: OrderedDict[str, list[Order]] = OrderedDict()
        for ord_obj in orders:
            summary = ord_obj.safety_summary or {}
            gid = summary.get("group_order_id") or (
                summary.get("checkout_group_id")
                if int(summary.get("checkout_group_size") or 1) > 1
                else None
            )
            if not gid:
                continue
            by_group.setdefault(str(gid), []).append(ord_obj)
        return list(by_group.items())

    def update_group(
        self,
        group_id: str,
        owner_user_id: uuid.UUID,
        *,
        name: str | None = None,
        occasion: str | None = None,
        active_recipient_id: str | None = None,
    ) -> GroupOrderRecord:
        record = self._require_owned(group_id, owner_user_id)
        if name is not None:
            cleaned = name.strip()
            if not cleaned:
                raise ValidationError("Group order name cannot be empty.")
            record.name = cleaned
        if occasion is not None and occasion.strip():
            record.occasion = occasion.strip()
        if active_recipient_id is not None:
            if not any(r.id == active_recipient_id for r in record.recipients):
                raise NotFoundError(
                    f"Recipient '{active_recipient_id}' was not found in group '{record.id}'."
                )
            record.active_recipient_id = active_recipient_id
        return self.store.save(record)

    def add_recipient(
        self,
        group_id: str,
        owner_user_id: uuid.UUID,
        *,
        name: str,
        city: str,
        address: str,
        phone: str = "",
        instructions: str = "",
        lat: float | None = None,
        lng: float | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] = (),
    ) -> GroupRecipientRecord:
        record = self._require_owned(group_id, owner_user_id)
        self._validate_coords(lat, lng)
        diet_val = diet_type.value if isinstance(diet_type, DietType) else diet_type
        recipient = GroupRecipientRecord(
            id=f"rcp-{uuid.uuid4().hex[:8]}",
            name=name.strip(),
            phone=(phone or "").strip(),
            city=city.strip(),
            address=address.strip(),
            instructions=(instructions or "").strip(),
            lat=lat,
            lng=lng,
            diet_type=str(diet_val).strip().lower() if diet_val else None,
            excluded_allergens=normalize_allergens(excluded_allergens),
        )
        record.recipients.append(recipient)
        if not record.active_recipient_id:
            record.active_recipient_id = recipient.id
        self.store.save(record)
        return recipient

    def update_recipient(
        self,
        group_id: str,
        recipient_id: str,
        owner_user_id: uuid.UUID,
        *,
        name: str | None = None,
        phone: str | None = None,
        city: str | None = None,
        address: str | None = None,
        instructions: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] | None = None,
    ) -> GroupRecipientRecord:
        record = self._require_owned(group_id, owner_user_id)
        target = next((r for r in record.recipients if r.id == recipient_id), None)
        if target is None:
            raise NotFoundError(f"Recipient '{recipient_id}' was not found in group '{record.id}'.")
        if name is not None:
            target.name = name.strip()
        if phone is not None:
            target.phone = phone.strip()
        if city is not None:
            city_changed = city.strip().lower() != target.city.lower()
            target.city = city.strip()
            if city_changed and lat is None and lng is None:
                target.lat = None
                target.lng = None
        if address is not None:
            target.address = address.strip()
        if instructions is not None:
            target.instructions = instructions.strip()
        if lat is not None or lng is not None:
            self._validate_coords(lat, lng)
            target.lat = lat
            target.lng = lng
        if diet_type is not None:
            diet_val = diet_type.value if isinstance(diet_type, DietType) else diet_type
            target.diet_type = str(diet_val).strip().lower() if diet_val else None
        if excluded_allergens is not None:
            target.excluded_allergens = normalize_allergens(excluded_allergens)
        self.store.save(record)
        return target

    def remove_recipient(
        self,
        group_id: str,
        recipient_id: str,
        owner_user_id: uuid.UUID,
    ) -> GroupOrderRecord:
        record = self._require_owned(group_id, owner_user_id)
        before = len(record.recipients)
        record.recipients = [r for r in record.recipients if r.id != recipient_id]
        if len(record.recipients) == before:
            raise NotFoundError(f"Recipient '{recipient_id}' was not found in group '{record.id}'.")
        record.item_assignments = {
            did: rid for did, rid in record.item_assignments.items() if rid != recipient_id
        }
        if record.active_recipient_id == recipient_id:
            record.active_recipient_id = record.recipients[0].id if record.recipients else None
        return self.store.save(record)

    def assign_dish(
        self,
        group_id: str,
        owner_user_id: uuid.UUID,
        *,
        dish_id: str,
        recipient_id: str,
    ) -> GroupOrderRecord:
        record = self._require_owned(group_id, owner_user_id)
        recipient = next((r for r in record.recipients if r.id == recipient_id), None)
        if recipient is None:
            raise NotFoundError(f"Recipient '{recipient_id}' was not found in group '{record.id}'.")
        cleaned_dish_id = dish_id.strip()
        dish = self.dish_service.get_dish(cleaned_dish_id)
        rest = self.restaurant_service.get_restaurant_details(dish.restaurant_id)
        if (
            recipient.lat is None
            and recipient.lng is None
            and rest.city.strip().lower() != recipient.city.strip().lower()
        ):
            raise ValidationError(
                f"Dish '{dish.name}' from '{rest.name}' ({rest.city}) cannot be assigned "
                f"to {recipient.name} in {recipient.city}."
            )
        record.item_assignments[cleaned_dish_id] = recipient_id
        return self.store.save(record)

    def search_recipient_restaurants(
        self,
        group_id: str,
        recipient_id: str,
        owner_user_id: uuid.UUID,
        *,
        cuisine: str | None = None,
        query: str | None = None,
        limit: int = 25,
    ) -> tuple[list[tuple[Any, float | None]], int, float | None, float | None]:
        record = self._require_owned(group_id, owner_user_id)
        recipient = next((r for r in record.recipients if r.id == recipient_id), None)
        if recipient is None:
            raise NotFoundError(f"Recipient '{recipient_id}' was not found in group '{record.id}'.")
        return self.restaurant_service.list_restaurants_nearby(
            city=recipient.city if (recipient.lat is None or recipient.lng is None) else None,
            cuisine=cuisine,
            query=query,
            lat=recipient.lat,
            lng=recipient.lng,
            radius_km=DEFAULT_NEARBY_RADIUS_KM,
            limit=min(limit, 25),
            offset=0,
        )

    def search_recipient_dishes(
        self,
        group_id: str,
        recipient_id: str,
        owner_user_id: uuid.UUID,
        *,
        query: str | None = None,
        global_diet_type: DietType | str | None = None,
        global_excluded_allergens: Sequence[str] = (),
        max_price: int | None = None,
        sort_by: str = "distance",
        limit: int = 25,
    ) -> DishSearchResult:
        record = self._require_owned(group_id, owner_user_id)
        recipient = next((r for r in record.recipients if r.id == recipient_id), None)
        if recipient is None:
            raise NotFoundError(f"Recipient '{recipient_id}' was not found in group '{record.id}'.")
        effective_diet = recipient.diet_type or global_diet_type
        merged_allergens = normalize_allergens(
            [*global_excluded_allergens, *recipient.excluded_allergens]
        )
        return self.dish_service.search_dishes(
            city=recipient.city if (recipient.lat is None or recipient.lng is None) else None,
            lat=recipient.lat,
            lng=recipient.lng,
            radius_km=DEFAULT_NEARBY_RADIUS_KM,
            only_open_restaurants=True,
            diet_type=effective_diet,
            excluded_allergens=merged_allergens,
            max_price=max_price,
            query=query,
            sort_by=sort_by,
            limit=min(limit, 25),
        )

    def preview_group_order(
        self,
        group_id: str,
        owner_user_id: uuid.UUID,
        session_key: str,
        *,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] = (),
        budget_limit: Decimal | None = None,
    ) -> OrderPreviewResult:
        record = self._require_owned(group_id, owner_user_id)
        if not record.recipients:
            raise ValidationError("Add at least one recipient before previewing a group order.")
        cart = self.cart_service.get_cart(session_key, user_id=owner_user_id)
        active_dish_ids = {item.dish_id for item in cart.items}
        if not active_dish_ids:
            raise ValidationError("Your cart is empty. Add dishes for your recipients first.")

        destinations: list[dict[str, Any]] = []
        for rcp in record.recipients:
            rcp_dishes = [
                did
                for did, assigned_id in record.item_assignments.items()
                if assigned_id == rcp.id and did in active_dish_ids
            ]
            if not rcp_dishes:
                continue
            destinations.append(
                {
                    "destination_id": rcp.id,
                    "label": f"{rcp.name} ({rcp.city})",
                    "recipient_name": rcp.name,
                    "recipient_phone": rcp.phone,
                    "city": rcp.city,
                    "delivery_instructions": rcp.instructions,
                    "delivery_address": rcp.address,
                    "delivery_lat": rcp.lat,
                    "delivery_lng": rcp.lng,
                    "dish_ids": rcp_dishes,
                }
            )
        if not destinations:
            raise ValidationError(
                "Assign at least one cart item to a recipient before previewing the group order."
            )

        primary_address = str(destinations[0]["delivery_address"])
        result = self.order_service.preview_order(
            session_key,
            delivery_address=primary_address,
            user_id=owner_user_id,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
            budget_limit=budget_limit,
            destinations=destinations,
            group_order_id=record.id,
            group_order_name=record.name,
            group_occasion=record.occasion,
        )
        record.checkout_group_id = (result.order.safety_summary or {}).get("checkout_group_id")
        self.store.save(record)
        return result

    def confirm_group_order(
        self,
        group_id: str,
        owner_user_id: uuid.UUID,
        session_key: str,
        *,
        order_id: uuid.UUID,
        confirmation_token: str,
        idempotency_key: str,
        user_confirmed: bool,
        high_value_confirmed: bool = False,
        diet_type: DietType | str | None = None,
        excluded_allergens: Sequence[str] = (),
        budget_limit: Decimal | None = None,
    ) -> OrderConfirmResult:
        record = self._require_owned(group_id, owner_user_id)
        result = self.order_service.confirm_order(
            order_id=order_id,
            confirmation_token=confirmation_token,
            idempotency_key=idempotency_key,
            user_confirmed=user_confirmed,
            high_value_confirmed=high_value_confirmed,
            user_id=owner_user_id,
            session_key=session_key,
            diet_type=diet_type,
            excluded_allergens=excluded_allergens,
            budget_limit=budget_limit,
        )
        record.status = "confirmed"
        record.checkout_group_id = (result.order.safety_summary or {}).get("checkout_group_id")
        self.store.save(record)
        return result
