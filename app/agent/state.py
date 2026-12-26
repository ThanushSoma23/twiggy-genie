"""Conversation state and monotonic constraint preservation for the Twiggy Genie agent.

Active customer safety constraints (allergens, dietary preference, budget, city,
and delivery address) are preserved across follow-up messages and never silently
dropped by the LLM or retrieved database text.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any

from app.services.safety_service import normalize_allergens

_DIET_STRICTNESS: dict[str, int] = {
    "nonveg": 0,
    "egg": 1,
    "veg": 2,
    "jain": 3,
}


@dataclass
class ConversationConstraints:
    """Preserved customer constraints across multi-turn conversations."""

    city: str | None = None
    delivery_address: str | None = None
    delivery_lat: float | None = None
    delivery_lng: float | None = None
    diet_type: str | None = None
    excluded_allergens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    min_spice_level: int | None = None
    max_spice_level: int | None = None
    budget: int | None = None
    quantity: int | None = None
    selected_restaurant_id: str | None = None
    selected_dish_id: str | None = None
    pending_order_id: str | None = None
    pending_confirmation_token: str | None = None
    awaiting_confirmation: bool = False
    awaiting_high_value_confirmation: bool = False
    last_order_id: str | None = None
    last_order_status: str | None = None

    def to_public_dict(self) -> dict[str, Any]:
        """Return non-secret constraint snapshot suitable for API responses (no tokens!)."""
        return {
            "city": self.city,
            "delivery_address": self.delivery_address,
            "diet_type": self.diet_type,
            "excluded_allergens": list(self.excluded_allergens),
            "cuisine": self.cuisine,
            "min_spice_level": self.min_spice_level,
            "max_spice_level": self.max_spice_level,
            "budget": self.budget,
            "quantity": self.quantity,
            "selected_restaurant_id": self.selected_restaurant_id,
            "selected_dish_id": self.selected_dish_id,
            "awaiting_confirmation": self.awaiting_confirmation,
            "awaiting_high_value_confirmation": self.awaiting_high_value_confirmation,
            "last_order_id": self.last_order_id,
            "last_order_status": self.last_order_status,
        }


def merge_constraints(
    existing: ConversationConstraints,
    *,
    city: str | None = None,
    delivery_address: str | None = None,
    delivery_lat: float | None = None,
    delivery_lng: float | None = None,
    diet_type: str | None = None,
    excluded_allergens: list[str] | None = None,
    cuisine: str | None = None,
    min_spice_level: int | None = None,
    max_spice_level: int | None = None,
    budget: int | None = None,
    quantity: int | None = None,
    selected_restaurant_id: str | None = None,
    selected_dish_id: str | None = None,
    allow_diet_relaxation: bool = False,
) -> ConversationConstraints:
    """Merge new turn constraints monotonically so safety rules are never silently lost."""
    merged_allergens = normalize_allergens(
        [*existing.excluded_allergens, *(excluded_allergens or [])]
    )

    # Preserve existing diet unless the new constraint is stricter (or explicitly overridden).
    new_diet = existing.diet_type
    if diet_type:
        candidate = diet_type.strip().lower()
        if candidate in _DIET_STRICTNESS:
            current_rank = _DIET_STRICTNESS.get(existing.diet_type or "", 0)
            is_stricter = _DIET_STRICTNESS[candidate] >= current_rank
            if existing.diet_type is None or allow_diet_relaxation or is_stricter:
                new_diet = candidate

    # Budget is preserved across follow-ups; when both exist, retain the tighter limit
    # only if the existing limit is absent or caller explicitly sets a new positive budget.
    new_budget = budget if (budget is not None and budget > 0) else existing.budget

    # Preserve spice bounds monotonically unless the new turn explicitly introduces
    # a conflicting bound (e.g., "spicy" after an earlier "mild" turn).
    new_min_spice = (
        min_spice_level if min_spice_level is not None else existing.min_spice_level
    )
    new_max_spice = (
        max_spice_level if max_spice_level is not None else existing.max_spice_level
    )
    if (
        min_spice_level is not None
        and max_spice_level is None
        and new_max_spice is not None
        and min_spice_level > new_max_spice
    ):
        new_max_spice = None
    elif (
        max_spice_level is not None
        and min_spice_level is None
        and new_min_spice is not None
        and max_spice_level < new_min_spice
    ):
        new_min_spice = None

    return ConversationConstraints(
        city=city.strip() if city and city.strip() else existing.city,
        delivery_address=(
            delivery_address.strip()
            if delivery_address and delivery_address.strip()
            else existing.delivery_address
        ),
        delivery_lat=delivery_lat if delivery_lat is not None else existing.delivery_lat,
        delivery_lng=delivery_lng if delivery_lng is not None else existing.delivery_lng,
        diet_type=new_diet,
        excluded_allergens=merged_allergens,
        cuisine=cuisine.strip() if cuisine and cuisine.strip() else existing.cuisine,
        min_spice_level=new_min_spice,
        max_spice_level=new_max_spice,
        budget=new_budget,
        quantity=quantity if (quantity is not None and quantity > 0) else existing.quantity,
        selected_restaurant_id=(
            selected_restaurant_id.strip()
            if selected_restaurant_id and selected_restaurant_id.strip()
            else existing.selected_restaurant_id
        ),
        selected_dish_id=(
            selected_dish_id.strip()
            if selected_dish_id and selected_dish_id.strip()
            else existing.selected_dish_id
        ),
        pending_order_id=existing.pending_order_id,
        pending_confirmation_token=existing.pending_confirmation_token,
        awaiting_confirmation=existing.awaiting_confirmation,
        awaiting_high_value_confirmation=existing.awaiting_high_value_confirmation,
        last_order_id=existing.last_order_id,
        last_order_status=existing.last_order_status,
    )


@dataclass
class ConversationMessage:
    role: str
    content: str


@dataclass
class ConversationState:
    conversation_id: str
    session_id: str
    constraints: ConversationConstraints = field(default_factory=ConversationConstraints)
    history: list[ConversationMessage] = field(default_factory=list)
    max_history: int = 20

    def add_message(self, role: str, content: str, *, max_history: int | None = None) -> None:
        limit = self.max_history if max_history is None else max_history
        self.history.append(ConversationMessage(role=role, content=content))
        if len(self.history) > limit:
            self.history = self.history[-limit:]


class InMemoryConversationStore:
    """Thread-safe, TTL-expiring, LRU-bounded single-process conversation store.

    Swap for Redis/PostgreSQL when scaling beyond a single worker process.
    """

    def __init__(
        self,
        *,
        ttl_seconds: float = 1800.0,
        max_conversations: int = 500,
        max_messages: int = 20,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        if ttl_seconds <= 0:
            raise ValueError("ttl_seconds must be greater than zero.")
        if max_conversations < 1:
            raise ValueError("max_conversations must be at least 1.")
        if max_messages < 1:
            raise ValueError("max_messages must be at least 1.")
        self.ttl_seconds = ttl_seconds
        self.max_conversations = max_conversations
        self.max_messages = max_messages
        self._clock = clock
        self._lock = threading.Lock()
        self._states: OrderedDict[tuple[str, str], tuple[ConversationState, float]] = OrderedDict()

    def _prune_expired_locked(self, now: float) -> int:
        expired = [
            key
            for key, (_, last_accessed) in self._states.items()
            if (now - last_accessed) >= self.ttl_seconds
        ]
        for key in expired:
            del self._states[key]
        return len(expired)

    def prune_expired(self) -> int:
        """Remove all conversations older than `ttl_seconds` and return count pruned."""
        with self._lock:
            return self._prune_expired_locked(self._clock())

    def get_or_create(self, session_id: str, conversation_id: str) -> ConversationState:
        key = (session_id, conversation_id)
        now = self._clock()
        with self._lock:
            self._prune_expired_locked(now)
            existing = self._states.get(key)
            if existing is not None:
                state, _ = existing
                state.max_history = self.max_messages
                self._states[key] = (state, now)
                self._states.move_to_end(key)
                return state

            while len(self._states) >= self.max_conversations:
                self._states.popitem(last=False)

            state = ConversationState(
                conversation_id=conversation_id,
                session_id=session_id,
                max_history=self.max_messages,
            )
            self._states[key] = (state, now)
            return state

    def count(self) -> int:
        """Return count of currently active (non-expired) conversations."""
        with self._lock:
            self._prune_expired_locked(self._clock())
            return len(self._states)

    def clear(self) -> None:
        with self._lock:
            self._states.clear()
