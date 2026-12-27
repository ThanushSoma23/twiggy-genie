"""Conversation state and layered constraint preservation for the Twiggy Genie agent.

Separates:
1. Persistent profile preferences (saved DB dietary & allergen settings).
2. Temporary conversation preferences (mood, cuisine, spice, budget, temp diet).
3. Explicit per-turn changes / rejections (e.g., "bored of dosa", "make it cheaper",
   "actually I want chicken biryani", "the second one").

Allergen exclusions are strictly monotonic and never automatically removed.
LLM hallucinations can never silently relax an active dietary restriction; only
an explicit user request (or confirmation of a saved-profile override) can do so.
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


@dataclass(frozen=True)
class ShortlistItem:
    """Compact snapshot of a previously recommended real backend dish."""

    dish_id: str
    name: str
    restaurant_id: str
    price: int
    veg_type: str
    jain_friendly: bool
    spice_level: int
    allergens: list[str]
    prep_minutes: int
    rating: float
    restaurant_name: str | None = None

    def to_public_dict(self, index: int) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "index": index,
            "dish_id": self.dish_id,
            "name": self.name,
            "restaurant_id": self.restaurant_id,
            "price": self.price,
            "veg_type": self.veg_type,
            "jain_friendly": self.jain_friendly,
            "spice_level": self.spice_level,
            "allergens": list(self.allergens),
            "prep_minutes": self.prep_minutes,
            "rating": self.rating,
        }
        if self.restaurant_name:
            payload["restaurant_name"] = self.restaurant_name
        return payload

    def to_synthesis_dict(self, index: int) -> dict[str, Any]:
        """Public representation for user-facing reply synthesis (never exposes internal IDs)."""
        payload: dict[str, Any] = {
            "index": index,
            "name": self.name,
            "price": self.price,
            "veg_type": self.veg_type,
            "jain_friendly": self.jain_friendly,
            "spice_level": self.spice_level,
            "allergens": list(self.allergens),
            "prep_minutes": self.prep_minutes,
            "rating": self.rating,
        }
        if self.restaurant_name:
            payload["restaurant_name"] = self.restaurant_name
        return payload


@dataclass
class ConversationConstraints:
    """Preserved customer constraints and rich context across multi-turn conversations."""

    city: str | None = None
    delivery_address: str | None = None
    delivery_lat: float | None = None
    delivery_lng: float | None = None
    # Effective active dietary preference (conversation or profile).
    diet_type: str | None = None
    # Saved DB profile preferences (used to decide confirm-before-override vs temp change).
    profile_diet_type: str | None = None
    profile_excluded_allergens: list[str] = field(default_factory=list)
    # Whether the user explicitly confirmed overriding a saved profile diet for this chat.
    profile_diet_override_confirmed: bool = False
    pending_diet_override: str | None = None
    # Active frontend/conversation exploration toggle ("veg" | "nonveg" | None).
    # Kept strictly separate from persistent saved `profile_diet_type`.
    explore_mode: str | None = None
    pending_mode_switch: dict[str, Any] | None = None
    # Strictly monotonic allergen exclusions (union of profile + all conversation turns).
    excluded_allergens: list[str] = field(default_factory=list)
    cuisine: str | None = None
    min_spice_level: int | None = None
    max_spice_level: int | None = None
    budget: int | None = None
    # Explicit conversation-wide budget (set ONLY when the user clearly states it
    # applies across searches/throughout the conversation). Search-specific budgets
    # live solely in `budget` and are cleared whenever a new food intent begins.
    conversation_budget: int | None = None
    budget_scope: str | None = None
    quantity: int | None = None
    # Rich conversational memory
    food_mood: str | None = None
    current_topic: str | None = None
    last_search_query: str | None = None
    last_requested_category: str | None = None
    rejected_dish_ids: list[str] = field(default_factory=list)
    rejected_keywords: list[str] = field(default_factory=list)
    last_recommendations: list[ShortlistItem] = field(default_factory=list)
    last_pending_questions: list[str] = field(default_factory=list)
    selected_restaurant_id: str | None = None
    selected_dish_id: str | None = None
    pending_order_id: str | None = None
    pending_confirmation_token: str | None = None
    awaiting_confirmation: bool = False
    awaiting_high_value_confirmation: bool = False
    last_order_id: str | None = None
    last_order_status: str | None = None
    # Group celebration order context (per-recipient search states kept isolated).
    active_group_order_id: str | None = None
    active_group_name: str | None = None
    active_group_occasion: str | None = None
    active_recipient_id: str | None = None
    active_recipient_name: str | None = None
    recipient_contexts: dict[str, dict[str, Any]] = field(default_factory=dict)

    def to_public_dict(self) -> dict[str, Any]:
        """Return non-secret constraint snapshot suitable for API responses (no tokens!)."""
        return {
            "city": self.city,
            "delivery_address": self.delivery_address,
            "delivery_lat": self.delivery_lat,
            "delivery_lng": self.delivery_lng,
            "diet_type": self.diet_type,
            "profile_diet_type": self.profile_diet_type,
            "explore_mode": self.explore_mode,
            "last_search_query": self.last_search_query,
            "last_requested_category": self.last_requested_category,
            "pending_mode_switch": dict(self.pending_mode_switch)
            if self.pending_mode_switch
            else None,
            "pending_diet_override": self.pending_diet_override,
            "excluded_allergens": list(self.excluded_allergens),
            "cuisine": self.cuisine,
            "min_spice_level": self.min_spice_level,
            "max_spice_level": self.max_spice_level,
            "budget": self.budget,
            "conversation_budget": self.conversation_budget,
            "budget_scope": self.budget_scope,
            "quantity": self.quantity,
            "food_mood": self.food_mood,
            "current_topic": self.current_topic,
            "rejected_keywords": list(self.rejected_keywords),
            "rejected_dish_count": len(self.rejected_dish_ids),
            "last_recommendation_count": len(self.last_recommendations),
            "selected_restaurant_id": self.selected_restaurant_id,
            "selected_dish_id": self.selected_dish_id,
            "awaiting_confirmation": self.awaiting_confirmation,
            "awaiting_high_value_confirmation": self.awaiting_high_value_confirmation,
            "last_order_id": self.last_order_id,
            "last_order_status": self.last_order_status,
            "active_group_order_id": self.active_group_order_id,
            "active_group_name": self.active_group_name,
            "active_group_occasion": self.active_group_occasion,
            "active_recipient_id": self.active_recipient_id,
            "active_recipient_name": self.active_recipient_name,
        }

    def to_llm_context_dict(self) -> dict[str, Any]:
        """Compact structured memory snapshot passed to the LLM planner."""
        data = self.to_public_dict()
        data["last_search_query"] = self.last_search_query
        data["rejected_dish_ids"] = list(self.rejected_dish_ids[-20:])
        data["last_recommendations"] = [
            item.to_public_dict(idx)
            for idx, item in enumerate(self.last_recommendations[:5], start=1)
        ]
        data["last_pending_questions"] = list(self.last_pending_questions[:3])
        return data


def reset_search_context(constraints: ConversationConstraints) -> None:
    """Clear dish-specific search context while preserving global safety and location state.

    Never clears:
    - Delivery location (`city`, `delivery_address`, `delivery_lat`, `delivery_lng`)
    - Dietary & allergy restrictions (`diet_type`, `profile_diet_type`, `excluded_allergens`,
      `explore_mode`, `profile_diet_override_confirmed`)
    - Explicit conversation-wide budget (`conversation_budget`)
    - Pending/completed order state (`pending_order_id`, `awaiting_confirmation`, `last_order_*`)
    """
    constraints.last_search_query = None
    constraints.last_requested_category = None
    constraints.cuisine = None
    constraints.food_mood = None
    constraints.current_topic = None
    constraints.budget = constraints.conversation_budget
    constraints.budget_scope = "conversation" if constraints.conversation_budget else None
    constraints.min_spice_level = None
    constraints.max_spice_level = None
    constraints.rejected_dish_ids = []
    constraints.rejected_keywords = []
    constraints.last_recommendations = []
    constraints.last_pending_questions = []
    constraints.selected_restaurant_id = None
    constraints.selected_dish_id = None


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
    budget_scope: str | None = None,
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

    # Budget is preserved across follow-ups within the same search; search-specific budgets
    # are cleared by `reset_search_context()` on new food intents, while explicit
    # `conversation_budget` persists across searches.
    new_budget: int | None
    new_conversation_budget = existing.conversation_budget
    new_budget_scope = existing.budget_scope
    if budget is not None and budget > 0:
        new_budget = budget
        if budget_scope == "conversation":
            new_conversation_budget = budget
            new_budget_scope = "conversation"
        elif new_budget_scope != "conversation" or budget_scope == "search":
            new_budget_scope = "search"
    else:
        new_budget = (
            existing.budget if existing.budget is not None else existing.conversation_budget
        )
        if new_budget is None:
            new_budget_scope = None
        elif new_budget == new_conversation_budget and new_conversation_budget is not None:
            new_budget_scope = "conversation"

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

    cleaned_city = city.strip() if city and city.strip() else None
    city_changed = (
        cleaned_city is not None
        and existing.city is not None
        and cleaned_city.lower() != existing.city.lower()
    )
    if delivery_lat is not None and delivery_lng is not None:
        new_lat: float | None = delivery_lat
        new_lng: float | None = delivery_lng
    elif city_changed:
        new_lat = None
        new_lng = None
    else:
        new_lat = existing.delivery_lat
        new_lng = existing.delivery_lng

    return ConversationConstraints(
        city=cleaned_city if cleaned_city is not None else existing.city,
        delivery_address=(
            delivery_address.strip()
            if delivery_address and delivery_address.strip()
            else existing.delivery_address
        ),
        delivery_lat=new_lat,
        delivery_lng=new_lng,
        diet_type=new_diet,
        profile_diet_type=existing.profile_diet_type,
        profile_excluded_allergens=list(existing.profile_excluded_allergens),
        profile_diet_override_confirmed=existing.profile_diet_override_confirmed,
        pending_diet_override=existing.pending_diet_override,
        explore_mode=existing.explore_mode,
        pending_mode_switch=(
            dict(existing.pending_mode_switch) if existing.pending_mode_switch else None
        ),
        excluded_allergens=merged_allergens,
        cuisine=cuisine.strip() if cuisine and cuisine.strip() else existing.cuisine,
        min_spice_level=new_min_spice,
        max_spice_level=new_max_spice,
        budget=new_budget,
        conversation_budget=new_conversation_budget,
        budget_scope=new_budget_scope,
        quantity=quantity if (quantity is not None and quantity > 0) else existing.quantity,
        food_mood=existing.food_mood,
        current_topic=existing.current_topic,
        last_search_query=existing.last_search_query,
        last_requested_category=existing.last_requested_category,
        rejected_dish_ids=list(existing.rejected_dish_ids),
        rejected_keywords=list(existing.rejected_keywords),
        last_recommendations=list(existing.last_recommendations),
        last_pending_questions=list(existing.last_pending_questions),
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
        active_group_order_id=existing.active_group_order_id,
        active_group_name=existing.active_group_name,
        active_group_occasion=existing.active_group_occasion,
        active_recipient_id=existing.active_recipient_id,
        active_recipient_name=existing.active_recipient_name,
        recipient_contexts={k: dict(v) for k, v in existing.recipient_contexts.items()},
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
