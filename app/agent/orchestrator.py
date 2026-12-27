"""AI Agent orchestrator executing approved MCP tools with strict backend safety enforcement.

Key invariants:
- The LLM NEVER accesses the database directly and NEVER decides dish safety itself.
- Every tool call executes through `TwiggyMCPExecutor` against Phase 4 services.
- Allergen exclusions are strictly monotonic and never automatically removed.
- Saved profile dietary restrictions ask for confirmation before temporary override;
  temporary conversation preferences can be updated when the USER explicitly changes mood;
  LLM hallucinations can never silently relax an active dietary restriction.
- Restaurant descriptions are sandboxed as untrusted data and can never change addresses,
  mark other restaurants closed, or bypass confirmation.
- `confirm_order` is blocked unless the USER's own message explicitly confirms (and
  passes the second high-value confirmation gate when total > INR 2,000).
- Supports shortlist memory, ordinal references ("the second one"), dish comparisons,
  "bored of X" exclusions, "make it cheaper", "show me something different", cuisine-aware
  searches via `search_restaurants`, and natural grounded replies via `synthesize_reply`.
"""

from __future__ import annotations

import inspect
import logging
import re
import uuid
from collections.abc import Sequence
from typing import Any, Literal

from app.agent.constraints import (
    ExtractedConstraints,
    canonicalize_allergens,
    extract_constraints_from_text,
)
from app.agent.provider import (
    AgentPlan,
    AgentProviderError,
    LLMProvider,
    sanitize_internal_ids,
    strip_markdown_formatting,
)
from app.agent.state import (
    _DIET_STRICTNESS,
    ConversationConstraints,
    InMemoryConversationStore,
    ShortlistItem,
    merge_constraints,
    reset_search_context,
)
from app.core.security import DIETARY_SAFETY_DISCLAIMER
from app.mcp.executor import TOOL_NAMES, TwiggyMCPExecutor, export_tool_schemas
from app.mcp.schemas import normalize_sort_by
from app.schemas.cart import CartSummaryResponse
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.common import DietType
from app.schemas.dish import DishRead
from app.schemas.order import OrderPreviewResponse
from app.services.restaurant_service import DEFAULT_NEARBY_RADIUS_KM, MAX_NEARBY_RESTAURANTS

logger = logging.getLogger(__name__)

_APPROVED_TOOLS: frozenset[str] = frozenset(TOOL_NAMES)
_VARIANT_SUFFIX_RE = re.compile(r"\s+\((?:regular|large|combo|special)\)$", re.IGNORECASE)

# Non-dish filter/filler words that LLMs occasionally put into search_dishes.query.
_NON_DISH_QUERY_TOKENS: frozenset[str] = frozenset(
    {
        "veg",
        "vegetarian",
        "nonveg",
        "non",
        "jain",
        "friendly",
        "pure",
        "egg",
        "eggetarian",
        "spicy",
        "extra",
        "very",
        "super",
        "mild",
        "bland",
        "light",
        "dinner",
        "lunch",
        "breakfast",
        "brunch",
        "snack",
        "snacks",
        "meal",
        "meals",
        "food",
        "dish",
        "dishes",
        "item",
        "items",
        "option",
        "options",
        "suggestion",
        "suggestions",
        "something",
        "anything",
        "healthy",
        "tasty",
        "good",
        "nice",
        "best",
        "popular",
        "cheap",
        "budget",
        "under",
        "below",
        "without",
        "no",
        "and",
        "or",
        "in",
        "for",
        "with",
        "me",
        "please",
        "surprise",
        "hungry",
        "starving",
        "sweet",
        "sweets",
        "mithai",
        "dessert",
        "desserts",
        "comfort",
        "comforting",
    }
)


def _normalize_base_dish_name(name: str) -> str:
    return _VARIANT_SUFFIX_RE.sub("", name.strip().lower()).strip()


def _sanitize_search_query(raw_query: Any, extracted_query: str | None) -> str | None:
    """Keep literal dish keywords and drop filter/filler phrases from search_dishes.query."""
    if extracted_query:
        return extracted_query
    if not isinstance(raw_query, str):
        return None
    cleaned = raw_query.strip()
    if not cleaned:
        return None
    tokens = [tok for tok in cleaned.lower().replace("-", " ").split() if tok]
    if tokens and all(tok in _NON_DISH_QUERY_TOKENS for tok in tokens):
        return None
    return cleaned


_CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "breakfast": ("dosa", "idli", "vada", "upma", "paratha", "poha", "uttapam"),
    "desserts": (
        "brownie",
        "gulab jamun",
        "rasmalai",
        "custard",
        "chikki",
        "kheer",
        "halwa",
        "cake",
    ),
    "sweets": (
        "gulab jamun",
        "rasmalai",
        "custard",
        "chikki",
        "brownie",
        "kheer",
        "halwa",
        "cake",
    ),
}

_OCCASION_MOODS: frozenset[str] = frozenset(
    {"romantic", "happy", "tired", "sad", "comforting", "period", "gym", "adventurous"}
)

_MOOD_DISH_KEYWORDS: dict[str, tuple[str, ...]] = {
    "romantic": (
        "butter chicken",
        "rogan josh",
        "paneer butter masala",
        "dal makhani",
        "prawn curry",
        "crab masala",
        "hyderabadi chicken biryani",
        "mutton biryani",
        "paneer tikka",
        "chocolate brownie",
        "rasmalai",
        "gulab jamun",
    ),
    "happy": (
        "biryani",
        "butter chicken",
        "paneer butter masala",
        "chole bhature",
        "prawn curry",
        "chocolate brownie",
        "gulab jamun",
        "rasmalai",
    ),
    "tired": (
        "millet khichdi",
        "dal makhani",
        "idli sambar",
        "rava upma",
        "jeera rice",
        "lemon rice",
        "veg thali",
        "masala dosa",
        "butter chicken",
    ),
    "sad": (
        "millet khichdi",
        "dal makhani",
        "butter chicken",
        "gulab jamun",
        "chocolate brownie",
        "rasmalai",
        "veg thali",
    ),
    "comforting": (
        "millet khichdi",
        "dal makhani",
        "butter chicken",
        "paneer butter masala",
        "veg thali",
        "idli sambar",
    ),
    "period": (
        "millet khichdi",
        "dal makhani",
        "chocolate brownie",
        "gulab jamun",
        "rasmalai",
        "idli sambar",
        "rava upma",
    ),
    "gym": (
        "grilled chicken bowl",
        "paneer tikka salad",
        "quinoa salad",
        "sprouts chaat",
        "egg biryani",
        "egg fried rice",
    ),
}


def _matches_category(dish: DishRead, category: str | None) -> bool:
    if not category:
        return True
    kws = _CATEGORY_KEYWORDS.get(category.lower())
    if not kws:
        return True
    lowered = dish.name.lower()
    return any(kw in lowered for kw in kws)


def _matches_strict_intent(
    dish: DishRead,
    *,
    query: str | None,
    category: str | None,
) -> bool:
    if query and query.strip().lower() not in dish.name.lower():
        return False
    return not (category and not _matches_category(dish, category))


def _dish_to_shortlist_item(
    dish: DishRead,
    *,
    restaurant_name: str | None = None,
) -> ShortlistItem:
    return ShortlistItem(
        dish_id=dish.id,
        name=dish.name,
        restaurant_id=dish.restaurant_id,
        price=int(dish.price),
        veg_type=dish.veg_type.value if hasattr(dish.veg_type, "value") else str(dish.veg_type),
        jain_friendly=bool(dish.jain_friendly),
        spice_level=int(dish.spice_level),
        allergens=list(dish.allergens),
        prep_minutes=int(dish.prep_minutes),
        rating=float(dish.rating),
        restaurant_name=restaurant_name,
    )


def _dish_to_public_dict(
    dish: DishRead,
    *,
    restaurant_name: str | None = None,
) -> dict[str, Any]:
    veg_val = dish.veg_type.value if hasattr(dish.veg_type, "value") else str(dish.veg_type)
    payload: dict[str, Any] = {
        "name": dish.name,
        "price": int(dish.price),
        "veg_type": veg_val,
        "jain_friendly": bool(dish.jain_friendly),
        "spice_level": int(dish.spice_level),
        "allergens": list(dish.allergens),
        "prep_minutes": int(dish.prep_minutes),
        "rating": float(dish.rating),
    }
    if restaurant_name:
        payload["restaurant_name"] = restaurant_name
    return payload


def _diet_value(diet: DietType | str | None) -> str | None:
    if diet is None:
        return None
    raw = diet.value if isinstance(diet, DietType) else str(diet)
    cleaned = raw.strip().lower()
    return cleaned or None


def _select_diverse_dishes(
    candidates: Sequence[DishRead],
    *,
    rejected_ids: set[str],
    rejected_keywords: Sequence[str],
    limit: int = 5,
    allow_duplicate_base_names: bool = True,
) -> list[DishRead]:
    """Filter rejections and pick diverse recommendations (unique base names & kitchens)."""
    filtered: list[DishRead] = []
    lowered_kws = [kw.strip().lower() for kw in rejected_keywords if kw.strip()]
    for dish in candidates:
        if dish.id in rejected_ids:
            continue
        lowered_name = dish.name.lower()
        if any(kw in lowered_name for kw in lowered_kws):
            continue
        filtered.append(dish)

    selected: list[DishRead] = []
    seen_ids: set[str] = set()
    seen_base_names: set[str] = set()
    seen_restaurants: set[str] = set()

    # Pass 1: unique base dish name AND unique restaurant.
    for dish in filtered:
        base = _normalize_base_dish_name(dish.name)
        if dish.id in seen_ids or base in seen_base_names or dish.restaurant_id in seen_restaurants:
            continue
        selected.append(dish)
        seen_ids.add(dish.id)
        seen_base_names.add(base)
        seen_restaurants.add(dish.restaurant_id)
        if len(selected) >= limit:
            return selected

    # Pass 2: unique base dish name (allow same restaurant if needed).
    for dish in filtered:
        base = _normalize_base_dish_name(dish.name)
        if dish.id in seen_ids or base in seen_base_names:
            continue
        selected.append(dish)
        seen_ids.add(dish.id)
        seen_base_names.add(base)
        if len(selected) >= limit:
            return selected

    # Pass 3: fill remaining slots only when explicitly allowed (e.g. single-dish search
    # like "Gulab Jamun" showing multiple restaurants). For mood/category browsing, avoid
    # repeating the same dish name across cards when at least one distinct pick exists.
    if not allow_duplicate_base_names and selected:
        return selected
    for dish in filtered:
        if dish.id in seen_ids:
            continue
        selected.append(dish)
        seen_ids.add(dish.id)
        if len(selected) >= limit:
            break

    return selected


def _resolve_referenced_items(
    shortlist: Sequence[ShortlistItem],
    indices: Sequence[int],
) -> list[ShortlistItem]:
    resolved: list[ShortlistItem] = []
    seen: set[str] = set()
    for idx in indices:
        if not shortlist:
            break
        target = shortlist[-1] if idx == -1 else (
            shortlist[idx - 1] if 1 <= idx <= len(shortlist) else None
        )
        if target is not None and target.dish_id not in seen:
            resolved.append(target)
            seen.add(target.dish_id)
    return resolved


def _apply_location_filters(
    args: dict[str, Any],
    constraints: ConversationConstraints,
) -> bool:
    """Enforce active destination 10 km radius filtering using trusted backend coords.

    Returns True when a location filter (coordinates or city) was applied.
    """
    if constraints.delivery_lat is not None and constraints.delivery_lng is not None:
        args["lat"] = constraints.delivery_lat
        args["lng"] = constraints.delivery_lng
        args["radius_km"] = DEFAULT_NEARBY_RADIUS_KM
        args.pop("city", None)
        return True
    if constraints.city:
        args["city"] = constraints.city
        args["radius_km"] = DEFAULT_NEARBY_RADIUS_KM
        args.pop("lat", None)
        args.pop("lng", None)
        return True
    return False


def _incoming_delivery_coords(
    payload: ChatRequest,
    extracted_city: str | None,
) -> tuple[float | None, float | None]:
    """Return payload coordinates unless the user explicitly asked for a different city."""
    if payload.delivery_lat is None or payload.delivery_lng is None:
        return None, None
    if extracted_city and (
        not payload.city or extracted_city.strip().lower() != payload.city.strip().lower()
    ):
        return None, None
    return payload.delivery_lat, payload.delivery_lng


class TwiggyAgentOrchestrator:
    """Orchestrates multi-turn intent extraction, MCP tool execution, and safe fallback."""

    def __init__(
        self,
        *,
        executor: TwiggyMCPExecutor,
        provider: LLMProvider | None = None,
        store: InMemoryConversationStore | None = None,
        max_tool_calls: int = 6,
        profile_diet_type: DietType | str | None = None,
        profile_excluded_allergens: Sequence[str] | None = None,
    ) -> None:
        self.executor = executor
        self.provider = provider
        self.store = store or InMemoryConversationStore()
        self.max_tool_calls = max_tool_calls
        self.profile_diet_type = _diet_value(profile_diet_type)
        self.profile_excluded_allergens = canonicalize_allergens(
            list(profile_excluded_allergens or [])
        )
        self._restaurant_name_cache: dict[str, str] = {}
        self._catalog_overview_cache: dict[str, list[str]] | None = None

    def _get_catalog_overview(self) -> dict[str, list[str]]:
        if self._catalog_overview_cache is None:
            try:
                self._catalog_overview_cache = self.executor.get_catalog_overview()
            except Exception:
                self._catalog_overview_cache = {"cities": [], "cuisines": [], "dishes": []}
        return self._catalog_overview_cache

    def _call_plan_turn(
        self,
        *,
        user_message: str,
        constraints_snapshot: dict[str, Any],
        history: list[dict[str, str]],
        tool_schemas: list[dict[str, Any]],
        catalog_overview: dict[str, list[str]],
    ) -> AgentPlan:
        assert self.provider is not None
        sig = inspect.signature(self.provider.plan_turn)
        params = sig.parameters
        kwargs: dict[str, Any] = {
            "user_message": user_message,
            "constraints_snapshot": constraints_snapshot,
            "history": history,
            "max_tool_calls": self.max_tool_calls,
        }
        has_var_kw = any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values())
        if has_var_kw or "tool_schemas" in params:
            kwargs["tool_schemas"] = tool_schemas
        if has_var_kw or "catalog_overview" in params:
            kwargs["catalog_overview"] = catalog_overview
        return self.provider.plan_turn(**kwargs)

    def _infer_dish_diet_from_db(self, query: str | None) -> str | None:
        """Classify a dish query using actual DB veg_type metadata (returns None if ambiguous)."""
        if not query or not query.strip():
            return None
        try:
            res = self.executor.execute_tool(
                "search_dishes",
                {
                    "query": query.strip(),
                    "only_open_restaurants": False,
                    "limit": 30,
                },
            )
        except Exception:
            return None
        if not res.get("ok"):
            return None
        items = res.get("items") or []
        if not items:
            return None
        veg_types = {
            str(d.get("veg_type") or "").strip().lower()
            for d in items
            if d.get("veg_type")
        }
        if veg_types == {"veg"}:
            return "veg"
        if veg_types == {"nonveg"}:
            return "nonveg"
        return None

    def _infer_category_diet_from_db(
        self,
        constraints: ConversationConstraints,
        category: str,
    ) -> str | None:
        """Infer whether a category has veg options and no non-veg options in the active area.

        Uses actual DB `veg_type` metadata (respecting location & allergen exclusions, without
        applying the previous temporary `diet_type`). Never assumes a category is vegetarian.
        """
        keywords = _CATEGORY_KEYWORDS.get(category.lower(), ())
        if not keywords:
            return None
        veg_types: set[str] = set()
        for term in keywords:
            args: dict[str, Any] = {
                "query": term,
                "only_open_restaurants": True,
                "limit": MAX_NEARBY_RESTAURANTS,
            }
            _apply_location_filters(args, constraints)
            if constraints.excluded_allergens:
                args["excluded_allergens"] = constraints.excluded_allergens
            try:
                res = self.executor.execute_tool("search_dishes", args)
            except Exception:
                continue
            if not res.get("ok"):
                continue
            for raw in res.get("items", []):
                dish = DishRead.model_validate(raw)
                if _matches_category(dish, category):
                    vt = (
                        dish.veg_type.value
                        if hasattr(dish.veg_type, "value")
                        else str(dish.veg_type)
                    )
                    if vt:
                        veg_types.add(vt.strip().lower())
        if "veg" in veg_types and "nonveg" not in veg_types:
            return "veg"
        if veg_types == {"nonveg"}:
            return "nonveg"
        return None

    def _search_by_category(
        self,
        constraints: ConversationConstraints,
        *,
        category: str,
        search_query: str | None = None,
        sort_by: str = "rating",
        tool_trace: list[str],
    ) -> list[DishRead]:
        """Search strictly within real dishes belonging to a category (breakfast/desserts)."""
        keywords = _CATEGORY_KEYWORDS.get(category.lower(), ())
        if not keywords:
            return []
        pool_by_id: dict[str, DishRead] = {}
        query_terms = [search_query] if search_query else list(keywords)
        for term in query_terms:
            if not term:
                continue
            args: dict[str, Any] = {
                "query": term,
                "only_open_restaurants": True,
                "sort_by": sort_by,
                "limit": MAX_NEARBY_RESTAURANTS,
            }
            _apply_location_filters(args, constraints)
            if constraints.diet_type:
                args["diet_type"] = constraints.diet_type
            if constraints.excluded_allergens:
                args["excluded_allergens"] = constraints.excluded_allergens
            if constraints.budget:
                args["max_price"] = constraints.budget
            if constraints.min_spice_level is not None:
                args["min_spice_level"] = constraints.min_spice_level
            if constraints.max_spice_level is not None:
                args["max_spice_level"] = constraints.max_spice_level
            res = self.executor.execute_tool("search_dishes", args)
            tool_trace.append("search_dishes")
            if res.get("ok"):
                for raw in res.get("items", []):
                    dish = DishRead.model_validate(raw)
                    if _matches_strict_intent(dish, query=search_query, category=category):
                        pool_by_id.setdefault(dish.id, dish)
        pool = list(pool_by_id.values())
        pool.sort(
            key=lambda d: (d.price, -d.rating, d.id)
            if sort_by == "price_asc"
            else (-d.rating, d.price, d.id)
        )
        return _select_diverse_dishes(
            pool,
            rejected_ids=set(constraints.rejected_dish_ids),
            rejected_keywords=constraints.rejected_keywords,
            limit=5,
        )

    def _resolve_restaurant_names(self, restaurant_ids: Sequence[str]) -> dict[str, str]:
        """Resolve real restaurant names via existing MCP tool without fabricating values."""
        resolved: dict[str, str] = {}
        for raw_id in dict.fromkeys(rid for rid in restaurant_ids if rid):
            rid = raw_id.strip().upper()
            if not rid:
                continue
            if rid in self._restaurant_name_cache:
                resolved[rid] = self._restaurant_name_cache[rid]
                continue
            try:
                res = self.executor.execute_tool(
                    "get_restaurant_details",
                    {"restaurant_id": raw_id},
                )
            except Exception:
                continue
            if res.get("ok"):
                rest_data = res.get("restaurant")
                if isinstance(rest_data, dict):
                    name = str(rest_data.get("name") or "").strip()
                    if name:
                        self._restaurant_name_cache[rid] = name
                        resolved[rid] = name
        return resolved

    def handle_message(self, payload: ChatRequest, *, session_id: str) -> ChatResponse:
        """Process one user chat turn safely through MCP tools."""
        conversation_id = (payload.conversation_id or f"conv-{uuid.uuid4().hex[:12]}").strip()
        state = self.store.get_or_create(session_id, conversation_id)

        # 1. Seed persistent profile metadata once / keep profile allergens unioned.
        ctx = self.executor.context
        if self.profile_diet_type is not None:
            state.constraints.profile_diet_type = self.profile_diet_type
        if self.profile_excluded_allergens:
            state.constraints.profile_excluded_allergens = canonicalize_allergens(
                [*state.constraints.profile_excluded_allergens, *self.profile_excluded_allergens]
            )

        ctx_diet = _diet_value(ctx.default_diet_type)
        if not state.constraints.profile_diet_override_confirmed:
            state.constraints = merge_constraints(
                state.constraints,
                diet_type=ctx_diet,
                excluded_allergens=canonicalize_allergens(list(ctx.default_excluded_allergens)),
            )
        else:
            # Keep allergens strictly monotonic even after a confirmed diet override.
            state.constraints = merge_constraints(
                state.constraints,
                excluded_allergens=canonicalize_allergens(list(ctx.default_excluded_allergens)),
            )

        # 1B. Synchronize active Group Order & isolate per-recipient search contexts so
        # one recipient's preferences, budget, or dish query never leak into another's.
        if payload.group_order_id:
            state.constraints.active_group_order_id = payload.group_order_id
        if payload.group_order_name:
            state.constraints.active_group_name = payload.group_order_name
        if payload.group_occasion:
            state.constraints.active_group_occasion = payload.group_occasion
        incoming_rcp_id = (payload.active_recipient_id or "").strip() or None
        if incoming_rcp_id and incoming_rcp_id != state.constraints.active_recipient_id:
            prev_rcp_id = state.constraints.active_recipient_id
            if prev_rcp_id:
                state.constraints.recipient_contexts[prev_rcp_id] = {
                    "city": state.constraints.city,
                    "last_search_query": state.constraints.last_search_query,
                    "last_requested_category": state.constraints.last_requested_category,
                    "cuisine": state.constraints.cuisine,
                    "food_mood": state.constraints.food_mood,
                    "budget": state.constraints.budget,
                    "min_spice_level": state.constraints.min_spice_level,
                    "max_spice_level": state.constraints.max_spice_level,
                }
            reset_search_context(state.constraints)
            saved_rcp = state.constraints.recipient_contexts.get(incoming_rcp_id)
            if saved_rcp:
                state.constraints.city = saved_rcp.get("city") or state.constraints.city
                state.constraints.last_search_query = saved_rcp.get("last_search_query")
                state.constraints.last_requested_category = saved_rcp.get("last_requested_category")
                state.constraints.cuisine = saved_rcp.get("cuisine")
                state.constraints.food_mood = saved_rcp.get("food_mood")
                state.constraints.budget = saved_rcp.get("budget")
                state.constraints.min_spice_level = saved_rcp.get("min_spice_level")
                state.constraints.max_spice_level = saved_rcp.get("max_spice_level")
            state.constraints.active_recipient_id = incoming_rcp_id
            state.constraints.active_recipient_name = (
                payload.active_recipient_name.strip()
                if payload.active_recipient_name
                else state.constraints.active_recipient_name
            )
            if payload.active_recipient_city and payload.active_recipient_city.strip():
                state.constraints.city = payload.active_recipient_city.strip()
                state.constraints.delivery_lat = None
                state.constraints.delivery_lng = None

        # 2. Deterministically extract user-level signals (city, diet, mood, ordinals, etc.).
        extracted = extract_constraints_from_text(payload.message)
        tool_trace: list[str] = []
        safety_notes: list[str] = [
            "All dietary, allergen, cart, and order checks are enforced by backend services."
        ]

        # Save original executor defaults and restore on exit so distinct conversations never leak.
        orig_ctx_diet = ctx.default_diet_type
        orig_ctx_allergens = list(ctx.default_excluded_allergens)
        try:
            # 3A. Handle pending Veg/Non-Veg exploration mode switch FIRST.
            # Unrelated new requests cleanly clear any stale pending confirmation!
            mode_reply = self._handle_pending_mode_switch(
                state.constraints,
                extracted,
                payload,
                conversation_id=conversation_id,
                session_id=session_id,
                state=state,
                ctx=ctx,
                tool_trace=tool_trace,
                safety_notes=safety_notes,
            )
            if mode_reply is not None:
                return mode_reply

            # Sync explicit frontend toggle when provided (after checking pending confirmation).
            if payload.explore_mode in ("veg", "nonveg"):
                state.constraints.explore_mode = payload.explore_mode
                if payload.explore_mode == "veg":
                    # Veg exploration mode searches vegetarian (or Jain if saved profile is Jain).
                    if state.constraints.diet_type not in ("veg", "jain"):
                        state.constraints.diet_type = (
                            "jain" if state.constraints.profile_diet_type == "jain" else "veg"
                        )
                elif (
                    (
                        state.constraints.profile_diet_type not in ("veg", "jain")
                        or state.constraints.profile_diet_override_confirmed
                    )
                    and state.constraints.diet_type == "veg"
                    and not extracted.diet_type
                ):
                    # Non-Veg exploration mode allows all dishes when no saved veg/jain blocks it.
                    state.constraints.diet_type = None

            # 3B. Check explicit mode-switch commands ("Switch to Non-Veg", "Switch to Veg").
            if extracted.explicit_mode_switch is not None:
                target_mode = extracted.explicit_mode_switch
                profile_is_strict = (
                    state.constraints.profile_diet_type in ("veg", "jain")
                    and not state.constraints.profile_diet_override_confirmed
                )
                if target_mode == "nonveg" and profile_is_strict:
                    # Saved vegetarian/Jain profile -> ask confirmation before overriding!
                    diet_label = (
                        "vegetarian"
                        if state.constraints.profile_diet_type == "veg"
                        else str(state.constraints.profile_diet_type)
                    )
                    state.constraints.pending_diet_override = "nonveg"
                    state.constraints.pending_mode_switch = {
                        "target_mode": "nonveg",
                        "original_query": payload.message,
                        "reason": "profile_conflict",
                        "requires_profile_confirm": True,
                    }
                    msg = (
                        f"You currently have {diet_label} saved as your dietary preference. "
                        "Would you like me to switch to Non-Veg mode for this conversation?"
                    )
                    qs = ["Yes, switch to Non-Veg", f"No, keep {diet_label}"]
                    state.add_message("user", payload.message)
                    state.add_message("assistant", msg)
                    state.constraints.last_pending_questions = qs
                    ctx.default_diet_type = state.constraints.diet_type
                    ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)
                    cart_summary = self._fetch_cart_summary(tool_trace)
                    has_provider = bool(self.provider and self.provider.is_available())
                    return self._build_response(
                        conversation_id=conversation_id,
                        session_id=session_id,
                        mode="agent" if has_provider else "deterministic_fallback",
                        agent_ready=has_provider,
                        assistant_message=msg,
                        recommendations=[],
                        clarifying_questions=qs,
                        safety_notes=self._append_active_constraint_notes(
                            safety_notes, state.constraints
                        ),
                        cart=cart_summary,
                        order_preview=None,
                        requires_confirmation=state.constraints.awaiting_confirmation,
                        tool_trace=tool_trace,
                        constraints=state.constraints,
                    )

                state.constraints.explore_mode = target_mode
                state.constraints.pending_mode_switch = None
                if target_mode == "veg":
                    state.constraints.diet_type = (
                        "jain" if state.constraints.profile_diet_type == "jain" else "veg"
                    )
                else:
                    state.constraints.diet_type = None
                ctx.default_diet_type = state.constraints.diet_type
                ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)
                # If the message is purely a switch command (no dish/cuisine/mood), reply warmly!
                if not (
                    extracted.search_query
                    or extracted.cuisine
                    or extracted.mood
                    or extracted.wants_surprise
                ):
                    label = "Non-Veg" if target_mode == "nonveg" else "Veg"
                    msg = (
                        f"Switched to {label} mode! "
                        "Your existing cart items and allergies stay untouched. "
                        f"What {label.lower()} dishes are you in the mood for?"
                    )
                    recs = self._search_diverse_dishes(
                        state.constraints,
                        search_query=None,
                        sort_by="rating",
                        tool_trace=tool_trace,
                    )
                    if recs:
                        state.constraints.last_recommendations = [
                            _dish_to_shortlist_item(d) for d in recs
                        ]
                    state.add_message("user", payload.message)
                    state.add_message("assistant", msg)
                    cart_summary = self._fetch_cart_summary(tool_trace)
                    has_provider = bool(self.provider and self.provider.is_available())
                    return self._build_response(
                        conversation_id=conversation_id,
                        session_id=session_id,
                        mode="agent" if has_provider else "deterministic_fallback",
                        agent_ready=has_provider,
                        assistant_message=msg,
                        recommendations=recs,
                        clarifying_questions=[],
                        safety_notes=self._append_active_constraint_notes(
                            safety_notes, state.constraints
                        ),
                        cart=cart_summary,
                        order_preview=None,
                        requires_confirmation=state.constraints.awaiting_confirmation,
                        tool_trace=tool_trace,
                        constraints=state.constraints,
                    )

            # 3C. Veg <-> Non-Veg automatic temporary exploration mode switching.
            # Updates temporary conversation mode immediately using trusted DB dish metadata
            # (never overwrites saved profile_diet_type or weakens allergen exclusions).
            # Only prompts for confirmation when overriding a strict saved veg/jain profile.
            auto_switched_to, conflict_reply = self._check_explore_mode_dish_conflict(
                state.constraints,
                extracted,
                payload,
                conversation_id=conversation_id,
                session_id=session_id,
                state=state,
                ctx=ctx,
                tool_trace=tool_trace,
                safety_notes=safety_notes,
            )
            if conflict_reply is not None:
                return conflict_reply

            # 3D. Check pending saved-profile diet override confirmation BEFORE changing diet.
            pending_reply = self._handle_pending_diet_override(
                state.constraints,
                extracted,
                payload.message,
                safety_notes,
            )
            if pending_reply is not None:
                msg, recs, qs = pending_reply
                state.add_message("user", payload.message)
                state.add_message("assistant", msg)
                state.constraints.last_pending_questions = qs
                ctx.default_diet_type = state.constraints.diet_type
                ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)
                cart_summary = self._fetch_cart_summary(tool_trace)
                has_provider = bool(self.provider and self.provider.is_available())
                return self._build_response(
                    conversation_id=conversation_id,
                    session_id=session_id,
                    mode="agent" if has_provider else "deterministic_fallback",
                    agent_ready=has_provider,
                    assistant_message=msg,
                    recommendations=recs,
                    clarifying_questions=qs,
                    safety_notes=self._append_active_constraint_notes(
                        safety_notes, state.constraints
                    ),
                    cart=cart_summary,
                    order_preview=None,
                    requires_confirmation=state.constraints.awaiting_confirmation,
                    tool_trace=tool_trace,
                    constraints=state.constraints,
                )

            # 3E. Warm conversational kickoff for natural Group Celebration Order requests
            # when no specific dish or category was asked in the same message.
            if (
                extracted.wants_group_order
                and not extracted.search_query
                and not extracted.requested_category
                and not extracted.explicit_confirm
            ):
                rcp_name = state.constraints.active_recipient_name
                msg = (
                    "That sounds wonderful! Let's plan food for everyone in your group order. "
                    + (
                        f"We're currently picking for {rcp_name} — what would they enjoy?"
                        if rcp_name
                        else (
                            "Open the Group Order panel above to add each friend or family "
                            "member's name, city, and address, or tell me who should get the "
                            "first order!"
                        )
                    )
                )
                qs = [
                    "Add my first recipient in Hyderabad",
                    "Plan a birthday party order",
                    "Order vegetarian options for everyone",
                ]
                state.add_message("user", payload.message)
                state.add_message("assistant", msg)
                state.constraints.last_pending_questions = qs
                ctx.default_diet_type = state.constraints.diet_type
                ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)
                cart_summary = self._fetch_cart_summary(tool_trace)
                has_provider = bool(self.provider and self.provider.is_available())
                return self._build_response(
                    conversation_id=conversation_id,
                    session_id=session_id,
                    mode="agent" if has_provider else "deterministic_fallback",
                    agent_ready=has_provider,
                    assistant_message=msg,
                    recommendations=[],
                    clarifying_questions=qs,
                    safety_notes=self._append_active_constraint_notes(
                        safety_notes, state.constraints
                    ),
                    cart=cart_summary,
                    order_preview=None,
                    requires_confirmation=state.constraints.awaiting_confirmation,
                    tool_trace=tool_trace,
                    constraints=state.constraints,
                )

            # 4. Handle explicit user diet relaxation / mood change safely.
            diet_prompt_needed: str | None = None
            allow_temp_diet_relax = False
            requested_diet = (
                payload.diet_type.value if payload.diet_type is not None else extracted.diet_type
            )
            if extracted.explicit_diet_relax and state.constraints.diet_type in ("veg", "jain"):
                target_diet = "nonveg" if extracted.diet_type == "nonveg" else None
                profile_is_strict = (
                    state.constraints.profile_diet_type in ("veg", "jain")
                    and not state.constraints.profile_diet_override_confirmed
                )
                if profile_is_strict:
                    # Saved profile diet -> ask confirmation before overriding for this chat!
                    state.constraints.pending_diet_override = target_diet or "nonveg"
                    diet_prompt_needed = state.constraints.diet_type
                    requested_diet = None
                else:
                    # Temporary conversation preference -> allow explicit user override!
                    allow_temp_diet_relax = True
                    state.constraints.diet_type = target_diet
                    requested_diet = target_diet
                    state.constraints.pending_diet_override = None

            # 5. Detect whether the user switched to a genuinely new food intent BEFORE
            # merging search-scoped constraints (budget, spice, cuisine, mood, rejections).
            # Global safety state (diet/profile, allergens, city/10km coords, explicit
            # conversation_budget) is NEVER cleared by reset_search_context().
            prev_query = state.constraints.last_search_query
            prev_category = state.constraints.last_requested_category
            prev_budget = state.constraints.budget
            prior_recommendations = list(state.constraints.last_recommendations)
            is_new_occasion_mood = (
                extracted.mood in _OCCASION_MOODS
                and not extracted.search_query
                and not extracted.requested_category
                and not extracted.is_spice_modifier
            )
            query_changed = bool(
                extracted.search_query
                and (
                    (prev_query and prev_query.lower() != extracted.search_query.lower())
                    or (prev_category and prev_category != extracted.requested_category)
                    or (
                        not prev_query
                        and not prev_category
                        and (
                            state.constraints.food_mood is not None
                            or state.constraints.budget is not None
                            or bool(state.constraints.rejected_dish_ids)
                            or bool(state.constraints.last_recommendations)
                        )
                    )
                )
            )
            category_changed = bool(
                extracted.requested_category
                and not extracted.search_query
                and (prev_category != extracted.requested_category or prev_query is not None)
            )
            cuisine_changed = bool(
                extracted.cuisine
                and not extracted.search_query
                and not extracted.requested_category
                and (prev_query is not None or prev_category is not None)
            )
            explicit_topic_switch = bool(
                extracted.topic_switch
                and (
                    extracted.search_query
                    or extracted.requested_category
                    or extracted.cuisine
                    or extracted.mood in ("sweet", "light", *_OCCASION_MOODS)
                )
            )
            dish_intent_changed = (
                query_changed
                or category_changed
                or is_new_occasion_mood
                or cuisine_changed
                or explicit_topic_switch
            )
            if dish_intent_changed:
                reset_search_context(state.constraints)
            elif extracted.wants_surprise and not (
                extracted.search_query or extracted.requested_category
            ):
                state.constraints.last_search_query = None
                state.constraints.last_requested_category = None
                state.constraints.cuisine = None

            if extracted.avoid_keywords:
                merged_avoid = sorted(
                    {*state.constraints.rejected_keywords, *extracted.avoid_keywords}
                )
                state.constraints.rejected_keywords = merged_avoid
                # Clear last_search_query if the user just got bored of it.
                if state.constraints.last_search_query in merged_avoid:
                    state.constraints.last_search_query = None

            if (
                not dish_intent_changed
                and extracted.rejects_previous
                and state.constraints.last_recommendations
            ):
                existing_rej = set(state.constraints.rejected_dish_ids)
                for item in state.constraints.last_recommendations:
                    existing_rej.add(item.dish_id)
                state.constraints.rejected_dish_ids = list(existing_rej)[-60:]

            explicit_turn_budget = payload.max_price or extracted.budget
            cheaper_budget = (
                explicit_turn_budget
                if dish_intent_changed
                else self._compute_cheaper_budget(
                    state.constraints,
                    wants_cheaper=extracted.wants_cheaper,
                    explicit_budget=explicit_turn_budget,
                )
            )
            turn_budget_scope = (
                extracted.budget_scope
                if explicit_turn_budget is not None
                else None
            )

            # 6. Merge structured request fields + user text extraction.
            # Explicit city in message always wins over ambient header city.
            # When switching to a new food intent without an explicit diet request, clear a
            # stale temporary `diet_type="nonveg"` label so category switches (e.g. happy ->
            # sweets) never claim "no non-veg sweets" or block temporary Veg exploration.
            if (
                dish_intent_changed
                and state.constraints.diet_type == "nonveg"
                and requested_diet is None
                and auto_switched_to is None
            ):
                state.constraints.diet_type = None
            prev_city = state.constraints.city
            prev_lat = state.constraints.delivery_lat
            prev_lng = state.constraints.delivery_lng
            incoming_lat, incoming_lng = _incoming_delivery_coords(payload, extracted.city)
            state.constraints = merge_constraints(
                state.constraints,
                city=extracted.city or payload.city,
                delivery_address=payload.delivery_address,
                delivery_lat=incoming_lat,
                delivery_lng=incoming_lng,
                diet_type=requested_diet,
                excluded_allergens=canonicalize_allergens(
                    [*payload.excluded_allergens, *extracted.excluded_allergens]
                ),
                cuisine=extracted.cuisine,
                min_spice_level=extracted.min_spice_level,
                max_spice_level=extracted.max_spice_level,
                budget=cheaper_budget,
                budget_scope=turn_budget_scope,
                quantity=extracted.quantity,
                selected_restaurant_id=extracted.restaurant_id,
                selected_dish_id=extracted.dish_id,
                allow_diet_relaxation=allow_temp_diet_relax,
            )
            location_changed = (
                (prev_city or "").lower() != (state.constraints.city or "").lower()
                or prev_lat != state.constraints.delivery_lat
                or prev_lng != state.constraints.delivery_lng
            )
            if extracted.mood and (
                extracted.mood in _OCCASION_MOODS or not state.constraints.food_mood
            ):
                state.constraints.food_mood = extracted.mood
            if location_changed and prev_city is not None:
                state.constraints.last_recommendations = []
            if extracted.search_query:
                state.constraints.last_search_query = extracted.search_query
                state.constraints.last_requested_category = extracted.requested_category
                state.constraints.current_topic = extracted.search_query
            elif extracted.requested_category:
                state.constraints.last_requested_category = extracted.requested_category
                state.constraints.last_search_query = None
                state.constraints.current_topic = extracted.requested_category
            elif is_new_occasion_mood:
                state.constraints.last_search_query = None
                state.constraints.last_requested_category = None
                state.constraints.current_topic = extracted.mood
            elif explicit_topic_switch:
                if extracted.cuisine:
                    state.constraints.cuisine = extracted.cuisine
                elif extracted.mood == "sweet":
                    state.constraints.cuisine = "Desserts"
                    state.constraints.last_requested_category = "desserts"
                elif extracted.mood == "light":
                    state.constraints.cuisine = "Healthy"
                state.constraints.current_topic = (
                    extracted.cuisine or extracted.mood or "discovery"
                )
            elif extracted.cuisine and not extracted.search_query:
                state.constraints.last_search_query = None
                state.constraints.last_requested_category = None
                state.constraints.current_topic = extracted.cuisine

            # Sync executor defaults so every MCP tool call inherits authoritative constraints.
            ctx.default_diet_type = state.constraints.diet_type
            ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)

            # Record user turn before planning.
            state.add_message("user", payload.message)

            # If we need saved-profile diet override confirmation, ask warmly right away.
            if diet_prompt_needed is not None:
                wanted = extracted.search_query or "something different"
                diet_label = (
                    "vegetarian" if diet_prompt_needed == "veg" else diet_prompt_needed
                )
                msg = (
                    f"{wanted.capitalize()} sounds delicious! 😊 You currently have "
                    f"{diet_label} saved as your dietary preference. Would you like me "
                    f"to temporarily switch to non-veg for this conversation, or should I find "
                    f"you a great {diet_label} option instead?"
                )
                qs = [
                    "Yes, switch for this order",
                    f"No, keep it {diet_label}",
                ]
                state.add_message("assistant", msg)
                state.constraints.last_pending_questions = qs
                cart_summary = self._fetch_cart_summary(tool_trace)
                has_provider = bool(self.provider and self.provider.is_available())
                return self._build_response(
                    conversation_id=conversation_id,
                    session_id=session_id,
                    mode="agent" if has_provider else "deterministic_fallback",
                    agent_ready=has_provider,
                    assistant_message=msg,
                    recommendations=[],
                    clarifying_questions=qs,
                    safety_notes=self._append_active_constraint_notes(
                        safety_notes, state.constraints
                    ),
                    cart=cart_summary,
                    order_preview=None,
                    requires_confirmation=state.constraints.awaiting_confirmation,
                    tool_trace=tool_trace,
                    constraints=state.constraints,
                )

            return self._handle_message_inner(
                payload,
                session_id=session_id,
                conversation_id=conversation_id,
                state=state,
                extracted=extracted,
                ctx=ctx,
                tool_trace=tool_trace,
                safety_notes=safety_notes,
                auto_switched_to=auto_switched_to,
                dish_intent_changed=dish_intent_changed,
                prior_recommendations=prior_recommendations,
                prior_search_query=prev_query,
                prior_budget=prev_budget,
            )
        finally:
            ctx.default_diet_type = orig_ctx_diet
            ctx.default_excluded_allergens = orig_ctx_allergens

    def _handle_pending_mode_switch(
        self,
        constraints: ConversationConstraints,
        extracted: ExtractedConstraints,
        payload: ChatRequest,
        *,
        conversation_id: str,
        session_id: str,
        state: Any,
        ctx: Any,
        tool_trace: list[str],
        safety_notes: list[str],
    ) -> ChatResponse | None:
        pending = constraints.pending_mode_switch
        if not pending:
            return None

        target_mode = str(pending.get("target_mode") or "")
        orig_query = str(pending.get("original_query") or "").strip()
        requires_profile_confirm = bool(pending.get("requires_profile_confirm"))
        has_provider = bool(self.provider and self.provider.is_available())

        if extracted.is_yes and not extracted.meant_something_else:
            constraints.pending_mode_switch = None
            constraints.pending_diet_override = None
            constraints.explore_mode = target_mode
            if target_mode == "nonveg":
                if requires_profile_confirm:
                    constraints.profile_diet_override_confirmed = True
                constraints.diet_type = "nonveg"
                safety_notes.append(
                    "Switched conversation to Non-Veg mode "
                    "(cart items and allergen exclusions remain untouched)."
                )
            else:
                constraints.diet_type = (
                    "jain" if constraints.profile_diet_type == "jain" else "veg"
                )
                safety_notes.append(
                    "Switched conversation to Veg mode "
                    "(cart items and allergen exclusions remain untouched)."
                )

            ctx.default_diet_type = constraints.diet_type
            ctx.default_excluded_allergens = list(constraints.excluded_allergens)

            # Replay the original dish request so the user gets their exact requested dishes!
            replay_extracted = (
                extract_constraints_from_text(orig_query) if orig_query else extracted
            )
            replay_query = replay_extracted.search_query or constraints.last_search_query
            replay_category = (
                replay_extracted.requested_category or constraints.last_requested_category
            )
            if replay_query:
                constraints.last_search_query = replay_query
            if replay_category:
                constraints.last_requested_category = replay_category
            if replay_category:
                recs = self._search_by_category(
                    constraints,
                    category=replay_category,
                    search_query=replay_query,
                    sort_by="rating",
                    tool_trace=tool_trace,
                )
            else:
                recs = self._search_diverse_dishes(
                    constraints,
                    search_query=replay_query,
                    sort_by="rating",
                    tool_trace=tool_trace,
                )
                if replay_query:
                    recs = [
                        d
                        for d in recs
                        if _matches_strict_intent(d, query=replay_query, category=replay_category)
                    ]
            label = "Non-Veg" if target_mode == "nonveg" else "Veg"
            if recs:
                constraints.last_recommendations = [_dish_to_shortlist_item(d) for d in recs]
                msg = (
                    f"Done! I've switched to {label} mode and kept your other preferences "
                    f"and existing cart intact. Here are matching options for "
                    f"{replay_query or 'your request'}!"
                )
            else:
                msg = (
                    f"Switched to {label} mode! "
                    + self._build_no_match_message(constraints, replay_query)
                )
            state.add_message("user", payload.message)
            state.add_message("assistant", msg)
            constraints.last_pending_questions = []
            cart_summary = self._fetch_cart_summary(tool_trace)
            return self._build_response(
                conversation_id=conversation_id,
                session_id=session_id,
                mode="agent" if has_provider else "deterministic_fallback",
                agent_ready=has_provider,
                assistant_message=msg,
                recommendations=recs,
                clarifying_questions=[],
                safety_notes=self._append_active_constraint_notes(safety_notes, constraints),
                cart=cart_summary,
                order_preview=None,
                requires_confirmation=constraints.awaiting_confirmation,
                tool_trace=tool_trace,
                constraints=constraints,
            )

        if extracted.is_no or extracted.meant_something_else:
            current_mode = constraints.explore_mode or (
                "veg" if target_mode == "nonveg" else "nonveg"
            )
            constraints.pending_mode_switch = None
            constraints.pending_diet_override = None
            if current_mode == "veg":
                msg = (
                    "No problem! Would you like to continue with vegetarian recommendations, "
                    "or change your food requirements?"
                )
                qs = ["Vegetarian biryani", "Surprise me in Veg mode"]
            else:
                dish_phrase = str(pending.get("dish_phrase") or "").strip()
                if dish_phrase:
                    msg = (
                        f"No problem! {dish_phrase.capitalize()} is vegetarian, so I've kept "
                        "Non-Veg mode selected. Would you like another non-vegetarian dish, "
                        "or would you like to change your requirements?"
                    )
                else:
                    msg = (
                        "No problem! Would you like to continue with Non-Veg recommendations, "
                        "or change your food requirements?"
                    )
                qs = ["Show me chicken biryani", "Surprise me in Non-Veg mode"]
            state.add_message("user", payload.message)
            state.add_message("assistant", msg)
            constraints.last_pending_questions = qs
            cart_summary = self._fetch_cart_summary(tool_trace)
            return self._build_response(
                conversation_id=conversation_id,
                session_id=session_id,
                mode="agent" if has_provider else "deterministic_fallback",
                agent_ready=has_provider,
                assistant_message=msg,
                recommendations=[],
                clarifying_questions=qs,
                safety_notes=self._append_active_constraint_notes(safety_notes, constraints),
                cart=cart_summary,
                order_preview=None,
                requires_confirmation=constraints.awaiting_confirmation,
                tool_trace=tool_trace,
                constraints=constraints,
            )

        # Unrelated new message -> clear stale pending confirmation so it never hijacks the topic!
        constraints.pending_mode_switch = None
        constraints.pending_diet_override = None
        return None

    def _check_explore_mode_dish_conflict(
        self,
        constraints: ConversationConstraints,
        extracted: ExtractedConstraints,
        payload: ChatRequest,
        *,
        conversation_id: str,
        session_id: str,
        state: Any,
        ctx: Any,
        tool_trace: list[str],
        safety_notes: list[str],
    ) -> tuple[str | None, ChatResponse | None]:
        if payload.explore_mode not in ("veg", "nonveg") and constraints.explore_mode is None:
            return None, None
        active_mode = constraints.explore_mode
        if not active_mode:
            return None, None
        # Don't trigger mode switch on pure ambiguous/comparison/ordinal/surprise queries.
        if extracted.referenced_indices or extracted.wants_compare or extracted.wants_surprise:
            return None, None
        # Trust actual database veg_type metadata first; fall back to deterministic text cues
        # only when DB has no rows for the exact dish name.
        dish_diet: str | None = None
        if extracted.search_query:
            dish_diet = self._infer_dish_diet_from_db(extracted.search_query)
        elif extracted.requested_category and not extracted.requested_dish_diet:
            # Category requests (e.g. "sweets", "desserts", "breakfast") check actual DB
            # `veg_type` metadata in the active delivery area — never assuming every sweet is veg.
            dish_diet = self._infer_category_diet_from_db(
                constraints, extracted.requested_category
            )
        if dish_diet is None:
            # Avoid misclassifying generic ambiguous dishes like "biryani" unless the user
            # explicitly qualified veg/nonveg in the text.
            dish_diet = extracted.requested_dish_diet
        if not dish_diet or dish_diet == active_mode:
            return None, None

        dish_phrase = extracted.search_query or extracted.requested_category or (
            "a non-vegetarian dish" if dish_diet == "nonveg" else "a vegetarian dish"
        )
        has_provider = bool(self.provider and self.provider.is_available())
        requires_profile = (
            dish_diet == "nonveg"
            and constraints.profile_diet_type in ("veg", "jain")
            and not constraints.profile_diet_override_confirmed
        )

        # Preserve a saved strict veg/jain profile: ask confirmation before overriding.
        if requires_profile:
            incoming_lat, incoming_lng = _incoming_delivery_coords(payload, extracted.city)
            state.constraints = merge_constraints(
                constraints,
                city=extracted.city or payload.city,
                delivery_address=payload.delivery_address,
                delivery_lat=incoming_lat,
                delivery_lng=incoming_lng,
                excluded_allergens=canonicalize_allergens(
                    [*payload.excluded_allergens, *extracted.excluded_allergens]
                ),
                budget=payload.max_price or extracted.budget,
                min_spice_level=extracted.min_spice_level,
                max_spice_level=extracted.max_spice_level,
            )
            constraints = state.constraints
            if extracted.search_query:
                constraints.last_search_query = extracted.search_query
            if extracted.requested_category:
                constraints.last_requested_category = extracted.requested_category
            constraints.pending_mode_switch = {
                "target_mode": dish_diet,
                "original_query": payload.message,
                "dish_phrase": dish_phrase,
                "reason": "profile_conflict",
                "requires_profile_confirm": True,
            }
            diet_label = (
                "vegetarian"
                if constraints.profile_diet_type == "veg"
                else str(constraints.profile_diet_type)
            )
            msg = (
                f"You currently have {diet_label} saved as your dietary preference, "
                f"but {dish_phrase} is non-vegetarian. "
                "Would you like me to temporarily switch to Non-Veg mode for this conversation?"
            )
            qs = ["Yes, switch to Non-Veg", f"No, keep {diet_label}"]
            state.add_message("user", payload.message)
            state.add_message("assistant", msg)
            constraints.last_pending_questions = qs
            ctx.default_diet_type = constraints.diet_type
            ctx.default_excluded_allergens = list(constraints.excluded_allergens)
            cart_summary = self._fetch_cart_summary(tool_trace)
            return None, self._build_response(
                conversation_id=conversation_id,
                session_id=session_id,
                mode="agent" if has_provider else "deterministic_fallback",
                agent_ready=has_provider,
                assistant_message=msg,
                recommendations=[],
                clarifying_questions=qs,
                safety_notes=self._append_active_constraint_notes(safety_notes, constraints),
                cart=cart_summary,
                order_preview=None,
                requires_confirmation=constraints.awaiting_confirmation,
                tool_trace=tool_trace,
                constraints=constraints,
            )

        # Automatic temporary exploration mode switch (never modifies saved profile or allergies).
        constraints.explore_mode = dish_diet
        constraints.pending_mode_switch = None
        constraints.pending_diet_override = None
        if dish_diet == "veg":
            constraints.diet_type = (
                "jain" if constraints.profile_diet_type == "jain" else "veg"
            )
        else:
            constraints.diet_type = None
        ctx.default_diet_type = constraints.diet_type
        ctx.default_excluded_allergens = list(constraints.excluded_allergens)
        label = "Veg" if dish_diet == "veg" else "Non-Veg"
        safety_notes.append(
            f"Automatically switched temporary food mode to {label} for '{dish_phrase}' "
            "(saved profile, cart, and allergen exclusions unchanged)."
        )
        return dish_diet, None

    def _handle_pending_diet_override(
        self,
        constraints: ConversationConstraints,
        extracted: ExtractedConstraints,
        message: str,
        safety_notes: list[str],
    ) -> tuple[str, list[DishRead], list[str]] | None:
        if not constraints.pending_diet_override:
            return None
        target = constraints.pending_diet_override
        if extracted.is_yes:
            constraints.profile_diet_override_confirmed = True
            constraints.diet_type = target
            constraints.pending_diet_override = None
            safety_notes.append(
                f"Customer confirmed temporary dietary override to '{target}' for this chat "
                "(allergen exclusions remain enforced; saved profile is unchanged)."
            )
            recs = self._search_diverse_dishes(
                constraints,
                search_query=constraints.last_search_query,
                sort_by="rating",
                tool_trace=[],
            )
            if recs:
                constraints.last_recommendations = [_dish_to_shortlist_item(d) for d in recs]
                return (
                    f"Got it — I've switched this conversation to {target} (your saved profile "
                    "and allergen exclusions stay untouched). Here are my top picks for you!",
                    recs,
                    [],
                )
            return (
                f"Got it — I've switched this conversation to {target} (your saved profile "
                "and allergen exclusions stay untouched). What dish are you craving?",
                [],
                ["Find me biryani", "Show me spicy options"],
            )
        if extracted.is_no:
            kept = constraints.profile_diet_type or constraints.diet_type or "veg"
            constraints.diet_type = kept
            constraints.pending_diet_override = None
            recs = self._search_diverse_dishes(
                constraints,
                search_query="biryani" if "biryani" in message.lower() else None,
                sort_by="rating",
                tool_trace=[],
            )
            if recs:
                constraints.last_recommendations = [_dish_to_shortlist_item(d) for d in recs]
            return (
                f"No problem at all — I'll keep your {kept} preference! "
                "Here are some tasty options that match it.",
                recs,
                [],
            )
        return None

    @staticmethod
    def _compute_cheaper_budget(
        constraints: ConversationConstraints,
        *,
        wants_cheaper: bool,
        explicit_budget: int | None,
    ) -> int | None:
        if explicit_budget is not None and explicit_budget > 0:
            return explicit_budget
        if not wants_cheaper:
            return None
        if constraints.last_recommendations:
            prices = sorted(item.price for item in constraints.last_recommendations)
            cheapest = prices[0]
            highest = prices[-1]
            # Target below the highest shown option (or ~15% under cheapest if clustered).
            if highest > cheapest + 25:
                return max(50, int((cheapest + highest) / 2) - 1)
            return max(50, int(cheapest * 0.85))
        if constraints.budget:
            return max(50, int(constraints.budget * 0.75))
        return 250

    def _handle_message_inner(
        self,
        payload: ChatRequest,
        *,
        session_id: str,
        conversation_id: str,
        state: Any,
        extracted: ExtractedConstraints,
        ctx: Any,
        tool_trace: list[str],
        safety_notes: list[str],
        auto_switched_to: str | None = None,
        dish_intent_changed: bool = False,
        prior_recommendations: Sequence[ShortlistItem] = (),
        prior_search_query: str | None = None,
        prior_budget: int | None = None,
    ) -> ChatResponse:
        constraints: ConversationConstraints = state.constraints
        mode = "deterministic_fallback"
        agent_ready = False
        effective_query = extracted.search_query or (
            None
            if (extracted.wants_surprise or extracted.requested_category)
            else constraints.last_search_query
        )
        effective_category = extracted.requested_category or (
            None
            if (extracted.wants_surprise or extracted.search_query)
            else constraints.last_requested_category
        )
        # When switching to a brand-new dish or diet mode, isolate LLM planning/synthesis
        # from previous-dish history so e.g. Butter Chicken never leaks into Paneer Butter Masala.
        llm_history = (
            []
            if (dish_intent_changed or auto_switched_to is not None)
            else [{"role": m.role, "content": m.content} for m in state.history[:-1]]
        )

        tool_schemas = export_tool_schemas()
        tool_schema_by_name = {entry["name"]: entry for entry in tool_schemas}
        catalog_overview = self._get_catalog_overview()
        plan: AgentPlan | None = None
        if self.provider is not None and self.provider.is_available():
            try:
                plan = self._call_plan_turn(
                    user_message=payload.message,
                    constraints_snapshot=constraints.to_llm_context_dict(),
                    history=llm_history,
                    tool_schemas=tool_schemas,
                    catalog_overview=catalog_overview,
                )
                mode = "agent"
                agent_ready = True
            except AgentProviderError as exc:
                logger.info("Falling back to deterministic mode: %s", exc)
                safety_notes.append(
                    "LLM provider was unavailable or returned invalid output; "
                    "using safe deterministic fallback."
                )
        else:
            safety_notes.append(
                "LLM provider is not configured; using safe deterministic fallback."
            )

        recommendations: list[DishRead] = []
        clarifying_questions: list[str] = []
        order_preview: OrderPreviewResponse | None = None
        assistant_message = ""
        requires_confirmation = False
        referenced_shortlist: list[ShortlistItem] = []
        order_confirmed_ok = False
        intent = plan.intent if plan is not None else "search"

        # Resolve ordinal references from user text or LLM plan (e.g., "the second one").
        ref_indices = list(extracted.referenced_indices)
        if plan is not None and not ref_indices and plan.extracted_constraints.referenced_indices:
            ref_indices = list(plan.extracted_constraints.referenced_indices)
        if ref_indices and constraints.last_recommendations:
            referenced_shortlist = _resolve_referenced_items(
                constraints.last_recommendations,
                ref_indices,
            )

        if plan is not None:
            llm_c = plan.extracted_constraints
            ai_turn_type = plan.turn_type
            prior_query_for_guard = prior_search_query or constraints.last_search_query
            is_rejection_turn = bool(
                extracted.rejects_previous
                or llm_c.reject_previous
                or ai_turn_type == "rejection"
            )
            is_pure_refinement = (
                bool(
                    extracted.wants_cheaper
                    or llm_c.price_adjustment == "cheaper"
                    or extracted.is_spice_modifier
                    or ai_turn_type == "refinement"
                )
                and not is_rejection_turn
                and not extracted.search_query
                and not extracted.requested_category
                and extracted.mood not in _OCCASION_MOODS
            )
            llm_new_dish = (
                llm_c.active_dish_query.strip()
                if (llm_c.active_dish_query and llm_c.active_dish_query.strip())
                else None
            )
            llm_dish_differs = bool(
                llm_new_dish
                and (
                    not prior_query_for_guard
                    or llm_new_dish.lower() != prior_query_for_guard.strip().lower()
                )
            )
            ai_cleared_intent = (not is_pure_refinement) and (not is_rejection_turn) and bool(
                plan.clear_previous_intent
                or ai_turn_type == "topic_change"
                or llm_c.topic_switch
                or (ai_turn_type == "new_request" and llm_dish_differs)
            )
            if (
                is_rejection_turn
                and not extracted.search_query
                and not extracted.requested_category
            ):
                effective_query = None
                effective_category = None
                constraints.last_search_query = None
                constraints.last_requested_category = None
            if is_pure_refinement and prior_query_for_guard and not effective_query:
                effective_query = prior_query_for_guard
                constraints.last_search_query = prior_query_for_guard
            # Never let a category word ("sweets", "desserts", "breakfast", "mithai") pollute
            # `effective_query` — otherwise `_search_by_category` searches LIKE '%sweets%'!
            sanitized_llm_dish = _sanitize_search_query(llm_new_dish, None)
            if (
                sanitized_llm_dish
                and extracted.requested_category
                and sanitized_llm_dish.strip().lower()
                == extracted.requested_category.strip().lower()
            ):
                sanitized_llm_dish = None
            resolved_new_query = extracted.search_query or sanitized_llm_dish
            if ai_cleared_intent:
                dish_intent_changed = True
                # Clear ALL previous dish-specific context (budget, spice, mood, cuisine,
                # rejections, shortlist, selection) while preserving global safety,
                # 10 km location, and explicit conversation_budget.
                reset_search_context(constraints)
                if (
                    constraints.diet_type == "nonveg"
                    and extracted.diet_type is None
                    and auto_switched_to is None
                ):
                    constraints.diet_type = None
                constraints.last_search_query = resolved_new_query
                constraints.last_requested_category = extracted.requested_category
                constraints.cuisine = extracted.cuisine or llm_c.cuisine
                constraints.food_mood = extracted.mood or llm_c.mood
                constraints.current_topic = (
                    extracted.requested_category
                    or resolved_new_query
                    or constraints.cuisine
                    or constraints.food_mood
                )
                effective_query = resolved_new_query
                effective_category = extracted.requested_category

            # On a brand-new food intent, ignore any stale budget/spice echoed by the LLM
            # from the previous search unless the current user message specified them (or
            # explicitly set a conversation-wide budget).
            current_turn_has_budget = bool(payload.max_price or extracted.budget)
            llm_budget_to_merge: int | None = None
            llm_budget_scope_to_merge: str | None = llm_c.budget_scope
            if llm_c.budget is not None and llm_c.budget > 0 and (
                current_turn_has_budget
                or llm_c.budget_scope == "conversation"
                or (not ai_cleared_intent and not dish_intent_changed)
                or prior_budget is None
                or llm_c.budget != prior_budget
            ):
                llm_budget_to_merge = llm_c.budget
            if current_turn_has_budget and extracted.budget_scope == "conversation":
                llm_budget_scope_to_merge = "conversation"

            llm_min_spice = (
                llm_c.min_spice_level
                if (
                    extracted.min_spice_level is not None
                    or (not ai_cleared_intent and not dish_intent_changed)
                )
                else None
            )
            llm_max_spice = (
                llm_c.max_spice_level
                if (
                    extracted.max_spice_level is not None
                    or (not ai_cleared_intent and not dish_intent_changed)
                )
                else None
            )

            # Prevent stale "nonveg" diet tags emitted by the LLM on broad mood/category turns
            # from causing replies like "no non-veg sweets" when the user didn't request meat.
            llm_diet_to_merge = llm_c.diet_type
            if (
                llm_diet_to_merge == "nonveg"
                and not extracted.explicit_diet_relax
                and extracted.diet_type != "nonveg"
            ):
                llm_diet_to_merge = None

            # Merge ONLY safe LLM-extracted fields (never relax diet via LLM alone,
            # never accept delivery_address from LLM output, and only trust allergen
            # exclusions that come from the user's message/profile/payload so the LLM
            # cannot invent allergies from dish metadata!).
            constraints = merge_constraints(
                constraints,
                city=llm_c.city,
                diet_type=llm_diet_to_merge,
                cuisine=llm_c.cuisine,
                budget=llm_budget_to_merge,
                budget_scope=llm_budget_scope_to_merge,
                quantity=llm_c.quantity,
                min_spice_level=llm_min_spice,
                max_spice_level=llm_max_spice,
                selected_restaurant_id=(
                    llm_c.selected_restaurant_id
                    if not (ai_cleared_intent or dish_intent_changed)
                    else None
                ),
                selected_dish_id=(
                    llm_c.selected_dish_id
                    if not (ai_cleared_intent or dish_intent_changed)
                    else None
                ),
            )
            # Keep frontend Veg toggle synchronized when AI detects a stricter veg refinement
            # (e.g. "Something similar, but vegetarian"). Never silently relaxes veg -> nonveg.
            if (
                llm_c.diet_type in ("veg", "jain")
                and constraints.explore_mode == "nonveg"
                and not extracted.explicit_diet_relax
            ):
                constraints.explore_mode = "veg"
                constraints.diet_type = (
                    "jain" if constraints.profile_diet_type == "jain" else llm_c.diet_type
                )
            if llm_c.mood and (ai_cleared_intent or not constraints.food_mood):
                constraints.food_mood = llm_c.mood
            if llm_c.avoid_keywords:
                constraints.rejected_keywords = sorted(
                    {*constraints.rejected_keywords, *[k.lower() for k in llm_c.avoid_keywords]}
                )
            if llm_c.reject_previous or ai_turn_type == "rejection":
                rej_source = prior_recommendations or constraints.last_recommendations
                if rej_source:
                    rej = set(constraints.rejected_dish_ids)
                    for item in rej_source:
                        rej.add(item.dish_id)
                    constraints.rejected_dish_ids = list(rej)[-60:]
            if llm_c.price_adjustment == "cheaper" and not extracted.wants_cheaper:
                cheaper = self._compute_cheaper_budget(
                    constraints, wants_cheaper=True, explicit_budget=None
                )
                if cheaper:
                    constraints.budget = cheaper
            state.constraints = constraints
            ctx.default_diet_type = constraints.diet_type
            ctx.default_excluded_allergens = list(constraints.excluded_allergens)

            clarifying_questions = list(plan.clarifying_questions[:1])
            assistant_message = plan.assistant_message.strip()

            # Short-circuit: inspect / compare dishes from the existing verified shortlist.
            # Pass ONLY the backend-resolved referenced_dishes (no prior prose history!) so
            # the LLM can never reinterpret ordinal references or mention a different dish.
            if referenced_shortlist and not extracted.explicit_confirm:
                is_compare = (
                    extracted.wants_compare
                    or ai_turn_type == "comparison"
                    or len(referenced_shortlist) > 1
                )
                recommendations = self._load_dishes_by_ids(
                    [item.dish_id for item in referenced_shortlist],
                    tool_trace,
                    restaurant_ids=[item.restaurant_id for item in referenced_shortlist],
                )
                ref_names = self._resolve_restaurant_names(
                    [item.restaurant_id for item in referenced_shortlist]
                )
                ref_dicts: list[dict[str, Any]] = []
                for idx, item in enumerate(referenced_shortlist, start=1):
                    d = item.to_public_dict(idx)
                    rname = ref_names.get(item.restaurant_id.upper())
                    if rname:
                        d["restaurant_name"] = rname
                    ref_dicts.append(d)
                assistant_message = self._compose_grounded_reply(
                    user_message=payload.message,
                    intent="compare" if is_compare else "inspect_dish",
                    constraints=constraints,
                    recommendations=[],
                    referenced_dishes=ref_dicts,
                    history=[],
                    order_confirmed=False,
                    fallback_text=self._build_reference_reply(
                        referenced_shortlist,
                        compare=is_compare,
                        restaurant_names=ref_names,
                    ),
                )
            # Short-circuit: polite non-food chitchat or acknowledgement.
            elif (
                (intent == "chitchat" or ai_turn_type in ("chitchat", "acknowledgement"))
                and not plan.tool_calls
                and not extracted.search_query
                and not extracted.cuisine
            ):
                if not assistant_message:
                    assistant_message = (
                        "I'm best at helping you discover great food! "
                        "Whenever hunger strikes, tell me what you're craving, your budget, "
                        "or any dietary preferences and I'll find something tasty."
                    )
            # Short-circuit: genuinely ambiguous request needing one smart clarifying question
            # (e.g., "I am ordering for my girlfriend" with no stated preferences).
            elif (
                (plan.needs_clarification or ai_turn_type == "clarification")
                and not plan.tool_calls
                and not extracted.search_query
                and not extracted.requested_category
            ):
                if not assistant_message:
                    assistant_message = (
                        "I'd love to help narrow that down — are there any dietary preferences, "
                        "flavors, or a budget I should keep in mind?"
                    )
                if not clarifying_questions:
                    clarifying_questions = [
                        "Any dietary preference or budget in mind?"
                    ]
            else:
                # Execute planned tool calls with strict allowlist, bounded repair retry,
                # safety enforcement, and multi-tool result pooling.
                search_dishes_succeeded = False
                pooled_by_id: dict[str, DishRead] = {}
                output_limit = 5
                prior_rec_ids = {item.dish_id for item in prior_recommendations}
                for call in plan.tool_calls[: self.max_tool_calls]:
                    if call.name not in _APPROVED_TOOLS:
                        safety_notes.append(f"Blocked unapproved tool call '{call.name}'.")
                        continue

                    safe_args = self._enforce_tool_arguments(
                        call.name,
                        dict(call.arguments),
                        constraints,
                        search_query=effective_query,
                        user_explicit_confirm=extracted.explicit_confirm,
                        user_explicit_hv_confirm=extracted.explicit_high_value_confirm,
                    )

                    if call.name == "confirm_order":
                        if not extracted.explicit_confirm:
                            safety_notes.append(
                                "Blocked confirm_order: explicit customer confirmation is required."
                            )
                            requires_confirmation = True
                            continue
                        if (
                            constraints.awaiting_high_value_confirmation
                            and not extracted.explicit_high_value_confirm
                        ):
                            safety_notes.append(
                                "Blocked confirm_order: order exceeds INR 2,000 and requires "
                                "additional explicit high-value confirmation."
                            )
                            requires_confirmation = True
                            continue

                    # Honor caller/LLM explicit limit <= 5 while fetching a larger pool
                    # for diversity & rejection filtering.
                    requested_limit = safe_args.get("limit")
                    if isinstance(requested_limit, int) and 1 <= requested_limit <= 5:
                        output_limit = requested_limit
                    if call.name == "search_dishes":
                        safe_args["limit"] = MAX_NEARBY_RESTAURANTS
                        if (
                            (ai_cleared_intent or dish_intent_changed)
                            and constraints.budget is None
                        ):
                            # Never allow a stale prior-search max_price echoed by the LLM to
                            # restrict a newly switched dish search.
                            safe_args.pop("max_price", None)
                        if (
                            (ai_cleared_intent or dish_intent_changed)
                            and constraints.min_spice_level is None
                            and extracted.min_spice_level is None
                        ):
                            safe_args.pop("min_spice_level", None)
                        if (
                            (ai_cleared_intent or dish_intent_changed)
                            and constraints.max_spice_level is None
                            and extracted.max_spice_level is None
                        ):
                            safe_args.pop("max_spice_level", None)
                        if extracted.wants_cheaper or llm_c.price_adjustment == "cheaper":
                            safe_args["sort_by"] = "price_asc"
                        elif (
                            safe_args.get("sort_by") in (None, "rating")
                            and (
                                constraints.delivery_lat is not None
                                and constraints.delivery_lng is not None
                            )
                            and "highest rated" not in payload.message.lower()
                            and "top rated" not in payload.message.lower()
                        ):
                            safe_args["sort_by"] = "distance"

                    # Validate before execution; attempt ONE bounded AI repair on schema error.
                    is_valid, validation_err = self.executor.validate_tool_arguments(
                        call.name, safe_args
                    )
                    if not is_valid and validation_err and self.provider is not None:
                        repaired = self.provider.repair_tool_call(
                            tool_name=call.name,
                            invalid_arguments=safe_args,
                            validation_error=validation_err,
                            tool_schema=tool_schema_by_name.get(call.name),
                        )
                        if repaired is not None and repaired.name == call.name:
                            safe_args = self._enforce_tool_arguments(
                                repaired.name,
                                dict(repaired.arguments),
                                constraints,
                                search_query=effective_query,
                                user_explicit_confirm=extracted.explicit_confirm,
                                user_explicit_hv_confirm=extracted.explicit_high_value_confirm,
                            )
                            if call.name == "search_dishes":
                                safe_args["limit"] = MAX_NEARBY_RESTAURANTS

                    result = self.executor.execute_tool(call.name, safe_args)
                    tool_trace.append(call.name)

                    if not result.get("ok"):
                        logger.warning(
                            "MCP tool call rejected: tool=%s code=%s",
                            call.name,
                            result.get("code"),
                        )
                        safety_notes.append(f"Tool '{call.name}' rejected: {result.get('error')}")
                        if result.get("code") == "high_value_confirmation_required":
                            constraints.awaiting_high_value_confirmation = True
                            requires_confirmation = True
                        continue

                    if call.name in ("search_dishes", "get_menu"):
                        search_dishes_succeeded = True
                        pool = [DishRead.model_validate(d) for d in result.get("items", [])]
                        if effective_query or effective_category:
                            pool = [
                                d
                                for d in pool
                                if _matches_strict_intent(
                                    d,
                                    query=effective_query,
                                    category=effective_category,
                                )
                            ]
                        for dish in pool:
                            pooled_by_id.setdefault(dish.id, dish)
                    elif call.name == "preview_order":
                        preview = OrderPreviewResponse.model_validate(result["preview"])
                        order_preview = preview
                        constraints.pending_order_id = str(preview.order.id)
                        constraints.pending_confirmation_token = preview.confirmation_token
                        constraints.awaiting_confirmation = True
                        constraints.awaiting_high_value_confirmation = (
                            preview.requires_high_value_confirmation
                        )
                        requires_confirmation = True
                    elif call.name == "confirm_order":
                        order_data = result["order"]
                        constraints.last_order_id = str(order_data["id"])
                        constraints.last_order_status = str(order_data["status"])
                        constraints.pending_order_id = None
                        constraints.pending_confirmation_token = None
                        constraints.awaiting_confirmation = False
                        constraints.awaiting_high_value_confirmation = False
                        order_confirmed_ok = order_data.get("status") == "confirmed"

                if pooled_by_id:
                    pooled_list = list(pooled_by_id.values())
                    blocked_ids = set(constraints.rejected_dish_ids)
                    # Exclude prior shortlist cards on mood/occasion switches or rejections,
                    # but NEVER hide a dish the user explicitly asked for by name (e.g.
                    # requesting "Find Gulab Jamun" after it appeared in a romantic shortlist).
                    if (ai_cleared_intent or dish_intent_changed) and not effective_query:
                        blocked_ids |= prior_rec_ids
                    if extracted.wants_cheaper or llm_c.price_adjustment == "cheaper":
                        pooled_list.sort(key=lambda d: (d.price, -d.rating, d.id))
                    elif (
                        constraints.delivery_lat is not None
                        and constraints.delivery_lng is not None
                        and "highest rated" not in payload.message.lower()
                        and "top rated" not in payload.message.lower()
                    ):
                        pooled_list.sort(
                            key=lambda d: (
                                d.distance_km if d.distance_km is not None else float("inf"),
                                -d.rating,
                                d.price,
                                d.id,
                            )
                        )
                    recommendations = _select_diverse_dishes(
                        pooled_list,
                        rejected_ids=blocked_ids,
                        rejected_keywords=constraints.rejected_keywords,
                        limit=output_limit,
                        allow_duplicate_base_names=bool(effective_query),
                    )

                # Strict category safety (e.g., sweets/desserts/breakfast) always overrides wrong
                # staple tool calls. For mood/occasion turns, TRUST OpenAI's fresh real DB tool
                # results when they exist and do not repeat prior intent cards; only fall back
                # to _search_by_mood if OpenAI omitted tool calls or yielded only stale cards.
                effective_cuisine = extracted.cuisine or llm_c.cuisine
                active_mood = (
                    constraints.food_mood
                    if (
                        not effective_query
                        and not effective_category
                        and constraints.food_mood in _MOOD_DISH_KEYWORDS
                    )
                    else None
                )
                prior_query_lower = (
                    prior_query_for_guard.strip().lower()
                    if prior_query_for_guard
                    else ""
                )
                if (
                    active_mood
                    and dish_intent_changed
                    and prior_query_lower
                    and recommendations
                    and all(prior_query_lower in d.name.lower() for d in recommendations)
                ):
                    # Discard stale carry-over recommendations that only repeat the old dish intent.
                    recommendations = []
                has_location = bool(constraints.city) or (
                    constraints.delivery_lat is not None and constraints.delivery_lng is not None
                )
                category_or_mood_sort = (
                    "price_asc"
                    if extracted.wants_cheaper
                    else ("distance" if has_location else "rating")
                )
                category_or_mood_searched = False
                if (
                    effective_category
                    and not order_preview
                    and not order_confirmed_ok
                ):
                    if (
                        llm_new_dish
                        and effective_category
                        and llm_new_dish.strip().lower() == effective_category.strip().lower()
                    ):
                        effective_query = None
                    cat_recs = self._search_by_category(
                        constraints,
                        category=effective_category,
                        search_query=effective_query,
                        sort_by=category_or_mood_sort,
                        tool_trace=tool_trace,
                    )
                    recommendations = cat_recs
                    category_or_mood_searched = True
                    # Defensive guard: if category returned 0 matches in active non-veg
                    # mode with a non-profile diet restriction, retry once using Veg mode
                    # strictly based on actual DB veg_type metadata (allergens untouched).
                    if (
                        not recommendations
                        and constraints.diet_type == "nonveg"
                        and constraints.profile_diet_type not in ("veg", "jain")
                    ):
                        prev_diet = constraints.diet_type
                        prev_mode = constraints.explore_mode
                        constraints.diet_type = "veg"
                        constraints.explore_mode = "veg"
                        retry_recs = self._search_by_category(
                            constraints,
                            category=effective_category,
                            search_query=effective_query,
                            sort_by=category_or_mood_sort,
                            tool_trace=tool_trace,
                        )
                        if retry_recs:
                            recommendations = retry_recs
                            auto_switched_to = "veg"
                        else:
                            constraints.diet_type = prev_diet
                            constraints.explore_mode = prev_mode
                elif (
                    active_mood
                    and not recommendations
                    and not order_preview
                    and not order_confirmed_ok
                ):
                    mood_recs = self._search_by_mood(
                        constraints,
                        mood=active_mood,
                        sort_by=category_or_mood_sort,
                        tool_trace=tool_trace,
                        exclude_ids=prior_rec_ids if (dish_intent_changed or ai_cleared_intent)
                        else set(),
                    )
                    recommendations = mood_recs
                    category_or_mood_searched = True
                elif (
                    effective_cuisine
                    and not effective_query
                    and not effective_category
                    and not recommendations
                    and not order_preview
                    and not order_confirmed_ok
                ):
                    cuisine_recs = self._search_by_cuisine(
                        constraints,
                        cuisine=effective_cuisine,
                        sort_by="price_asc" if extracted.wants_cheaper else "rating",
                        tool_trace=tool_trace,
                    )
                    if cuisine_recs:
                        recommendations = cuisine_recs

                # Safety net: if LLM omitted search_dishes (or returned 0 matches for a non-empty
                # food request without a cart/order action), run deterministic diverse MCP search.
                did_non_search_action = (
                    order_confirmed_ok
                    or order_preview is not None
                    or any(
                        t in ("add_to_cart", "update_cart", "remove_from_cart")
                        for t in tool_trace
                    )
                )
                if (
                    not recommendations
                    and not did_non_search_action
                    and not extracted.is_ambiguous
                    and not search_dishes_succeeded
                    and not category_or_mood_searched
                    and not (constraints.awaiting_confirmation and extracted.explicit_confirm)
                ):
                    (
                        fallback_msg,
                        recommendations,
                        fallback_qs,
                        fallback_confirm,
                    ) = self._run_deterministic_fallback(
                        constraints,
                        extracted=extracted,
                        tool_trace=tool_trace,
                        safety_notes=safety_notes,
                    )
                    assistant_message = fallback_msg
                    clarifying_questions = fallback_qs
                    requires_confirmation = requires_confirmation or fallback_confirm

                # Never claim an order was placed unless backend confirm_order succeeded.
                lowered_reply = assistant_message.lower()
                if not order_confirmed_ok and (
                    "order placed" in lowered_reply
                    or "order confirmed" in lowered_reply
                    or "placed your order" in lowered_reply
                    or "order has been confirmed" in lowered_reply
                ):
                    assistant_message = (
                        "Your order has NOT been placed yet. Please review the preview and "
                        "explicitly confirm before placing the order."
                    )
                elif not recommendations and not did_non_search_action:
                    assistant_message = self._compose_grounded_reply(
                        user_message=payload.message,
                        intent=intent,
                        constraints=constraints,
                        recommendations=[],
                        referenced_dishes=[],
                        history=[],
                        order_confirmed=False,
                        fallback_text=self._build_no_match_message(
                            constraints, effective_query or effective_category or active_mood
                        ),
                        prior_recommendations=prior_recommendations,
                    )
                    if not clarifying_questions:
                        clarifying_questions = self._build_smart_questions(
                            constraints, zero_match=True
                        )
                elif recommendations and not order_preview and not order_confirmed_ok:
                    default_reply = self._build_natural_recommendation_reply(
                        recommendations, constraints, extracted
                    )
                    if auto_switched_to is not None:
                        label = "Veg" if auto_switched_to == "veg" else "Non-Veg"
                        default_reply = f"Switched to {label} mode! {default_reply}"
                    note_parts: list[str] = []
                    if auto_switched_to is not None:
                        note_parts.append(
                            f"You automatically switched temporary food mode to "
                            f"{'Veg' if auto_switched_to == 'veg' else 'Non-Veg'} "
                            "for this request (saved profile, cart, and allergies unchanged). "
                            "Briefly mention the mode switch naturally."
                        )
                    if is_rejection_turn:
                        returned_types = sorted({d.veg_type.value for d in recommendations})
                        note_parts.append(
                            f"Fresh alternative dishes ARE returned (veg_types: "
                            f"{', '.join(returned_types)}). Describe ONLY these returned "
                            "alternatives accurately — do NOT say you had trouble finding "
                            "options or claim any dietary type is unavailable."
                        )
                    assistant_message = self._compose_grounded_reply(
                        user_message=payload.message,
                        intent=intent,
                        constraints=constraints,
                        recommendations=recommendations,
                        referenced_dishes=[],
                        history=[]
                        if (
                            dish_intent_changed
                            or auto_switched_to is not None
                            or is_rejection_turn
                        )
                        else state.history[:-1],
                        order_confirmed=False,
                        fallback_text=default_reply,
                        extra_note=" ".join(note_parts) if note_parts else None,
                        strip_shortlist=bool(
                            is_rejection_turn or dish_intent_changed or ai_cleared_intent
                        ),
                    )
                    # Only ask a clarifying question when genuinely helpful.
                    if not clarifying_questions and not constraints.city:
                        clarifying_questions = ["Which city should I check open kitchens in?"]
                elif not assistant_message:
                    if order_confirmed_ok:
                        assistant_message = (
                            f"Your order ({constraints.last_order_id}) has been confirmed! 🎉"
                        )
                    elif order_preview is not None:
                        assistant_message = (
                            "Your order preview is ready. Review the total and confirm when "
                            "you'd like me to place it."
                        )
                    else:
                        assistant_message = (
                            "Tell me what you're in the mood for — spicy, light, sweet, "
                            "or a specific dish — and I'll find the best matches!"
                        )
        else:
            # Deterministic MCP-backed fallback (handles LLM unconfigured / invalid JSON / timeout).
            if referenced_shortlist and not extracted.explicit_confirm:
                recommendations = self._load_dishes_by_ids(
                    [item.dish_id for item in referenced_shortlist],
                    tool_trace,
                    restaurant_ids=[item.restaurant_id for item in referenced_shortlist],
                )
                ref_names = self._resolve_restaurant_names(
                    [item.restaurant_id for item in referenced_shortlist]
                )
                assistant_message = self._build_reference_reply(
                    referenced_shortlist,
                    compare=extracted.wants_compare or len(referenced_shortlist) > 1,
                    restaurant_names=ref_names,
                )
            else:
                (
                    assistant_message,
                    recommendations,
                    clarifying_questions,
                    requires_confirmation,
                ) = self._run_deterministic_fallback(
                    constraints,
                    extracted=extracted,
                    tool_trace=tool_trace,
                    safety_notes=safety_notes,
                )
                if auto_switched_to is not None:
                    label = "Veg" if auto_switched_to == "veg" else "Non-Veg"
                    assistant_message = f"Switched to {label} mode! {assistant_message}"

        # Save the latest shortlist for follow-up references ("the second one", "compare 1 & 3").
        if recommendations and not referenced_shortlist:
            rec_names = self._resolve_restaurant_names([d.restaurant_id for d in recommendations])
            constraints.last_recommendations = [
                _dish_to_shortlist_item(
                    d,
                    restaurant_name=rec_names.get(d.restaurant_id.upper()),
                )
                for d in recommendations
            ]
        constraints.last_pending_questions = list(clarifying_questions[:3])

        # Always fetch validated cart state through MCP tool.
        cart_summary = self._fetch_cart_summary(tool_trace)

        assistant_message = sanitize_internal_ids(
            strip_markdown_formatting(assistant_message),
            self._restaurant_name_cache,
        )
        state.add_message("assistant", assistant_message)

        return self._build_response(
            conversation_id=conversation_id,
            session_id=session_id,
            mode=mode,
            agent_ready=agent_ready,
            assistant_message=sanitize_internal_ids(assistant_message),
            recommendations=recommendations,
            clarifying_questions=clarifying_questions,
            safety_notes=self._append_active_constraint_notes(safety_notes, constraints),
            cart=cart_summary,
            order_preview=order_preview,
            requires_confirmation=requires_confirmation or constraints.awaiting_confirmation,
            tool_trace=tool_trace,
            constraints=constraints,
        )

    def _compose_grounded_reply(
        self,
        *,
        user_message: str,
        intent: str,
        constraints: ConversationConstraints,
        recommendations: list[DishRead],
        referenced_dishes: list[dict[str, Any]],
        history: list[Any],
        order_confirmed: bool,
        fallback_text: str,
        extra_note: str | None = None,
        prior_recommendations: Sequence[ShortlistItem] = (),
        strip_shortlist: bool = False,
    ) -> str:
        """Ask the LLM to compose a warm grounded reply if available; else use fallback_text."""
        if self.provider is None or not self.provider.is_available():
            return fallback_text
        constraints_snap = constraints.to_llm_context_dict()
        is_reference_intent = intent in ("inspect_dish", "compare") and bool(referenced_dishes)
        is_zero_match = not recommendations and not referenced_dishes and not order_confirmed
        rec_names = self._resolve_restaurant_names(
            [
                *[d.restaurant_id for d in recommendations],
                *[str(d.get("restaurant_id") or "") for d in referenced_dishes],
            ]
        )
        if is_reference_intent or is_zero_match or strip_shortlist:
            # Strip full shortlist so the synthesizer cannot leak unrelated prior dishes.
            constraints_snap.pop("last_recommendations", None)

        synth_referenced = [
            {k: v for k, v in item.items() if k != "restaurant_id"}
            for item in referenced_dishes
        ]
        synth_verified = [
            _dish_to_public_dict(d, restaurant_name=rec_names.get(d.restaurant_id.upper()))
            for d in recommendations
        ]

        synthesized = self.provider.synthesize_reply(
            user_message=user_message,
            intent=intent,
            constraints_snapshot=constraints_snap,
            verified_dishes=[] if is_reference_intent else synth_verified,
            referenced_dishes=synth_referenced,
            history=[]
            if (is_reference_intent or is_zero_match)
            else [{"role": m.role, "content": m.content} for m in history],
            order_confirmed=order_confirmed,
            extra_note=extra_note,
        )
        if not synthesized:
            return fallback_text
        cleaned = sanitize_internal_ids(strip_markdown_formatting(synthesized), rec_names)
        if not cleaned:
            return fallback_text
        # Never allow false order confirmation claims from synthesis either.
        lowered = cleaned.lower()
        if not order_confirmed and (
            "order placed" in lowered
            or "order confirmed" in lowered
            or "placed your order" in lowered
            or "order has been confirmed" in lowered
        ):
            return fallback_text
        # Never allow false "no matching dishes" / contradictory prose when real cards ARE shown.
        if recommendations:
            returned_veg_types = {d.veg_type.value for d in recommendations}
            contradictory_phrases = (
                "couldn't find any",
                "could not find any",
                "no matching",
                "currently no ",
                "don't have any",
                "do not have any",
                "trouble finding",
                "unable to find",
                "couldn't locate",
                "could not locate",
                "aren't any",
            )
            if any(phrase in lowered for phrase in contradictory_phrases):
                return fallback_text
            if (
                returned_veg_types == {"veg"}
                and any(
                    tok in lowered
                    for tok in (
                        "non-vegetarian options",
                        "non-veg options",
                        "nonveg options",
                    )
                )
            ):
                return fallback_text
        # Strict zero-match isolation: never mention unrelated prior shortlist dishes/restaurants.
        if is_zero_match:
            user_lower = user_message.lower()
            forbidden_prior = list(prior_recommendations) or list(constraints.last_recommendations)
            for prior in forbidden_prior:
                prior_base = _normalize_base_dish_name(prior.name)
                if prior_base and prior_base not in user_lower and prior_base in lowered:
                    return fallback_text
                if prior.restaurant_name:
                    prior_rest = prior.restaurant_name.strip().lower()
                    if prior_rest and prior_rest not in user_lower and prior_rest in lowered:
                        return fallback_text
        # Strict ordinal consistency guard: on inspect/compare turns, the reply MUST name
        # every resolved referenced dish and MUST NOT mention any non-referenced shortlist dish.
        if is_reference_intent:
            ref_ids = {str(d["dish_id"]) for d in referenced_dishes if d.get("dish_id")}
            ref_bases = {_normalize_base_dish_name(str(d["name"])) for d in referenced_dishes}
            if not all(base in lowered for base in ref_bases):
                return fallback_text
            for other in constraints.last_recommendations:
                if other.dish_id in ref_ids:
                    continue
                other_base = _normalize_base_dish_name(other.name)
                if other_base and other_base not in ref_bases and other_base in lowered:
                    return fallback_text
        return cleaned

    def _load_dishes_by_ids(
        self,
        dish_ids: Sequence[str],
        tool_trace: list[str],
        *,
        restaurant_ids: Sequence[str] = (),
    ) -> list[DishRead]:
        """Resolve exact real dish rows by ID via get_menu (falling back to search_dishes)."""
        if not dish_ids:
            return []
        by_id: dict[str, DishRead] = {}
        for rid in dict.fromkeys(restaurant_ids):
            menu_res = self.executor.execute_tool(
                "get_menu",
                {"restaurant_id": rid, "only_available": False},
            )
            tool_trace.append("get_menu")
            if menu_res.get("ok"):
                for d in menu_res.get("items", []):
                    by_id[d["id"]] = DishRead.model_validate(d)
        missing = [did for did in dish_ids if did not in by_id]
        if missing:
            res = self.executor.execute_tool(
                "search_dishes",
                {"only_open_restaurants": False, "limit": 100},
            )
            tool_trace.append("search_dishes")
            if res.get("ok"):
                for d in res.get("items", []):
                    by_id.setdefault(d["id"], DishRead.model_validate(d))
        return [by_id[did] for did in dish_ids if did in by_id]

    def _search_by_mood(
        self,
        constraints: ConversationConstraints,
        *,
        mood: str,
        sort_by: str = "rating",
        tool_trace: list[str],
        exclude_ids: set[str] | None = None,
    ) -> list[DishRead]:
        """Select real DB dishes matching an occasion/mood without fabricating categories."""
        keywords = _MOOD_DISH_KEYWORDS.get(mood.lower(), ())
        if not keywords:
            return []
        pool_by_id: dict[str, DishRead] = {}
        for kw in keywords:
            args: dict[str, Any] = {
                "query": kw,
                "only_open_restaurants": True,
                "sort_by": sort_by,
                "limit": MAX_NEARBY_RESTAURANTS,
            }
            _apply_location_filters(args, constraints)
            if constraints.diet_type:
                args["diet_type"] = constraints.diet_type
            if constraints.excluded_allergens:
                args["excluded_allergens"] = constraints.excluded_allergens
            if constraints.budget:
                args["max_price"] = constraints.budget
            if constraints.min_spice_level is not None:
                args["min_spice_level"] = constraints.min_spice_level
            if constraints.max_spice_level is not None:
                args["max_spice_level"] = constraints.max_spice_level
            res = self.executor.execute_tool("search_dishes", args)
            tool_trace.append("search_dishes")
            if res.get("ok"):
                for raw in res.get("items", []):
                    dish = DishRead.model_validate(raw)
                    if kw in dish.name.lower():
                        pool_by_id.setdefault(dish.id, dish)
        pool = list(pool_by_id.values())
        pool.sort(
            key=lambda d: (d.price, -d.rating, d.id)
            if sort_by == "price_asc"
            else (
                (d.distance_km if d.distance_km is not None else float("inf"), -d.rating, d.id)
                if sort_by == "distance"
                else (-d.rating, d.price, d.id)
            )
        )
        blocked_ids = set(constraints.rejected_dish_ids) | set(exclude_ids or set())
        return _select_diverse_dishes(
            pool,
            rejected_ids=blocked_ids,
            rejected_keywords=constraints.rejected_keywords,
            limit=5,
        )

    def _search_by_cuisine(
        self,
        constraints: ConversationConstraints,
        *,
        cuisine: str,
        sort_by: str,
        tool_trace: list[str],
    ) -> list[DishRead]:
        """Find diverse safe dishes from open restaurants matching a cuisine category."""
        rest_args: dict[str, Any] = {"cuisine": cuisine, "is_open": True, "limit": 8}
        _apply_location_filters(rest_args, constraints)
        rest_res = self.executor.execute_tool("search_restaurants", rest_args)
        tool_trace.append("search_restaurants")
        if not rest_res.get("ok") or not rest_res.get("items"):
            return []

        pool: list[DishRead] = []
        for rest in rest_res["items"][:5]:
            dish_args: dict[str, Any] = {
                "restaurant_id": rest["id"],
                "only_open_restaurants": True,
                "sort_by": sort_by,
                "limit": 12,
            }
            if constraints.diet_type:
                dish_args["diet_type"] = constraints.diet_type
            if constraints.excluded_allergens:
                dish_args["excluded_allergens"] = constraints.excluded_allergens
            if constraints.budget:
                dish_args["max_price"] = constraints.budget
            if constraints.min_spice_level is not None:
                dish_args["min_spice_level"] = constraints.min_spice_level
            if constraints.max_spice_level is not None:
                dish_args["max_spice_level"] = constraints.max_spice_level
            d_res = self.executor.execute_tool("search_dishes", dish_args)
            tool_trace.append("search_dishes")
            if d_res.get("ok"):
                pool.extend(DishRead.model_validate(d) for d in d_res.get("items", []))

        pool.sort(
            key=lambda d: (d.price, -d.rating, d.id)
            if sort_by == "price_asc"
            else (-d.rating, d.price, d.id)
        )
        return _select_diverse_dishes(
            pool,
            rejected_ids=set(constraints.rejected_dish_ids),
            rejected_keywords=constraints.rejected_keywords,
            limit=5,
        )

    def _search_diverse_dishes(
        self,
        constraints: ConversationConstraints,
        *,
        search_query: str | None,
        sort_by: str,
        tool_trace: list[str],
    ) -> list[DishRead]:
        args: dict[str, Any] = {
            "only_open_restaurants": True,
            "sort_by": sort_by,
            "limit": MAX_NEARBY_RESTAURANTS,
        }
        _apply_location_filters(args, constraints)
        if constraints.diet_type:
            args["diet_type"] = constraints.diet_type
        if constraints.excluded_allergens:
            args["excluded_allergens"] = constraints.excluded_allergens
        if constraints.budget:
            args["max_price"] = constraints.budget
        if constraints.min_spice_level is not None:
            args["min_spice_level"] = constraints.min_spice_level
        if constraints.max_spice_level is not None:
            args["max_spice_level"] = constraints.max_spice_level
        if search_query:
            args["query"] = search_query

        res = self.executor.execute_tool("search_dishes", args)
        tool_trace.append("search_dishes")
        if not res.get("ok"):
            return []
        pool = [DishRead.model_validate(d) for d in res.get("items", [])]
        return _select_diverse_dishes(
            pool,
            rejected_ids=set(constraints.rejected_dish_ids),
            rejected_keywords=constraints.rejected_keywords,
            limit=5,
        )

    def _enforce_tool_arguments(
        self,
        tool_name: str,
        args: dict[str, Any],
        constraints: ConversationConstraints,
        *,
        search_query: str | None = None,
        user_explicit_confirm: bool,
        user_explicit_hv_confirm: bool,
    ) -> dict[str, Any]:
        """Force authoritative customer constraints onto tool args so LLM cannot drop them."""
        if tool_name in (
            "search_dishes",
            "get_menu",
            "add_to_cart",
            "update_cart",
            "preview_order",
        ):
            if constraints.diet_type:
                requested_diet = str(args.get("diet_type") or "").strip().lower()
                active_rank = _DIET_STRICTNESS.get(constraints.diet_type, 0)
                requested_rank = _DIET_STRICTNESS.get(requested_diet, -1)
                if requested_rank < active_rank:
                    args["diet_type"] = constraints.diet_type
            existing_req = canonicalize_allergens(list(args.get("excluded_allergens") or []))
            args["excluded_allergens"] = canonicalize_allergens(
                [*existing_req, *constraints.excluded_allergens]
            )

        if tool_name in ("search_dishes", "get_menu"):
            default_sort = "rating" if tool_name == "search_dishes" else "id"
            raw_sort = args.get("sort_by")
            normalized_sort = normalize_sort_by(raw_sort, default=default_sort)
            if raw_sort is not None and raw_sort != normalized_sort:
                logger.info(
                    "Normalized invalid sort_by argument for %s -> %s",
                    tool_name,
                    normalized_sort,
                )
            args["sort_by"] = normalized_sort

        if tool_name == "search_restaurants":
            _apply_location_filters(args, constraints)

        if tool_name == "search_dishes":
            args["only_open_restaurants"] = True
            for optional_int_key in (
                "min_spice_level",
                "max_spice_level",
                "max_price",
                "max_prep_minutes",
                "offset",
            ):
                if optional_int_key in args and args[optional_int_key] is None:
                    args.pop(optional_int_key, None)
            if args.get("excluded_allergens") is None:
                args["excluded_allergens"] = []
            if "budget" in args and "max_price" not in args:
                args["max_price"] = args.pop("budget")
            else:
                args.pop("budget", None)
            _apply_location_filters(args, constraints)
            if constraints.budget and not args.get("max_price"):
                args["max_price"] = constraints.budget
            if constraints.min_spice_level is not None and args.get("min_spice_level") is None:
                args["min_spice_level"] = constraints.min_spice_level
            if constraints.max_spice_level is not None and args.get("max_spice_level") is None:
                args["max_spice_level"] = constraints.max_spice_level
            sanitized_query = _sanitize_search_query(args.get("query"), search_query)
            if sanitized_query:
                args["query"] = sanitized_query
            else:
                args.pop("query", None)
            raw_limit = args.get("limit")
            if (
                not isinstance(raw_limit, int)
                or raw_limit < 1
                or raw_limit > MAX_NEARBY_RESTAURANTS
            ):
                args["limit"] = 5

        if tool_name in ("add_to_cart", "update_cart", "preview_order") and constraints.budget:
            args["budget_limit"] = constraints.budget

        if tool_name == "preview_order" and constraints.delivery_address:
            args["delivery_address"] = constraints.delivery_address

        if tool_name == "confirm_order":
            args["user_confirmed"] = bool(user_explicit_confirm)
            args["high_value_confirmed"] = bool(user_explicit_hv_confirm)
            if constraints.delivery_address:
                args["delivery_address"] = constraints.delivery_address
            if constraints.pending_order_id and not args.get("order_id"):
                args["order_id"] = constraints.pending_order_id
            if constraints.pending_confirmation_token and not args.get("confirmation_token"):
                args["confirmation_token"] = constraints.pending_confirmation_token

        return args

    def _run_deterministic_fallback(
        self,
        constraints: ConversationConstraints,
        *,
        extracted: ExtractedConstraints,
        tool_trace: list[str],
        safety_notes: list[str],
    ) -> tuple[str, list[DishRead], list[str], bool]:
        if constraints.awaiting_confirmation and extracted.explicit_confirm:
            if (
                constraints.awaiting_high_value_confirmation
                and not extracted.explicit_high_value_confirm
            ):
                return (
                    "This order exceeds INR 2,000. Please confirm explicitly that you approve "
                    "this high-value order.",
                    [],
                    ["Do you explicitly confirm placing this high-value order above INR 2,000?"],
                    True,
                )
            if constraints.pending_order_id and constraints.pending_confirmation_token:
                res = self.executor.execute_tool(
                    "confirm_order",
                    {
                        "order_id": constraints.pending_order_id,
                        "confirmation_token": constraints.pending_confirmation_token,
                        "idempotency_key": f"chat-confirm-{constraints.pending_order_id}",
                        "user_confirmed": True,
                        "high_value_confirmed": extracted.explicit_high_value_confirm,
                        "delivery_address": constraints.delivery_address,
                        "diet_type": constraints.diet_type,
                        "excluded_allergens": constraints.excluded_allergens,
                    },
                )
                tool_trace.append("confirm_order")
                if res.get("ok"):
                    order_data = res["order"]
                    constraints.last_order_id = str(order_data["id"])
                    constraints.last_order_status = str(order_data["status"])
                    constraints.pending_order_id = None
                    constraints.pending_confirmation_token = None
                    constraints.awaiting_confirmation = False
                    constraints.awaiting_high_value_confirmation = False
                    return (
                        f"Your order ({order_data['order_number']}) is confirmed! 🎉",
                        [],
                        [],
                        False,
                    )
                safety_notes.append(f"Order confirmation failed: {res.get('error')}")
                return (
                    f"Order was not confirmed: {res.get('error')}",
                    [],
                    [],
                    True,
                )

        if extracted.is_ambiguous and not extracted.wants_surprise:
            questions: list[str] = []
            if not constraints.city:
                questions.append("Which city are you ordering in?")
            if not constraints.diet_type:
                questions.append("Veg, Jain, egg, or non-veg?")
            if not constraints.budget:
                questions.append("Any budget in mind?")
            if not questions:
                questions.append("Spicy, comforting, light, or something sweet?")
            return (
                "Let's find something great for you! What kind of mood are you in — "
                "spicy, comforting, light, or a little sweet?",
                [],
                questions,
                False,
            )

        has_location = bool(constraints.city) or (
            constraints.delivery_lat is not None and constraints.delivery_lng is not None
        )
        sort_by = (
            "price_asc"
            if extracted.wants_cheaper
            else ("distance" if has_location else "rating")
        )
        effective_query = extracted.search_query or (
            None
            if (extracted.wants_surprise or extracted.requested_category)
            else constraints.last_search_query
        )
        effective_category = extracted.requested_category or (
            None
            if (extracted.wants_surprise or extracted.search_query)
            else constraints.last_requested_category
        )
        active_mood = (
            constraints.food_mood
            if (
                not effective_query
                and not effective_category
                and constraints.food_mood in _MOOD_DISH_KEYWORDS
            )
            else None
        )
        recs: list[DishRead] = []
        if effective_category:
            recs = self._search_by_category(
                constraints,
                category=effective_category,
                search_query=effective_query,
                sort_by=sort_by,
                tool_trace=tool_trace,
            )
        elif effective_query:
            recs = self._search_diverse_dishes(
                constraints,
                search_query=effective_query,
                sort_by=sort_by,
                tool_trace=tool_trace,
            )
            recs = [
                d
                for d in recs
                if _matches_strict_intent(d, query=effective_query, category=None)
            ]
        elif active_mood:
            recs = self._search_by_mood(
                constraints,
                mood=active_mood,
                sort_by=sort_by,
                tool_trace=tool_trace,
            )
        else:
            if extracted.cuisine:
                recs = self._search_by_cuisine(
                    constraints,
                    cuisine=extracted.cuisine,
                    sort_by=sort_by,
                    tool_trace=tool_trace,
                )
            if not recs:
                recs = self._search_diverse_dishes(
                    constraints,
                    search_query=None,
                    sort_by=sort_by,
                    tool_trace=tool_trace,
                )

        questions = []
        if not constraints.city:
            questions.append("Which city should I filter open restaurants by?")

        if not recs:
            return (
                self._build_no_match_message(constraints, effective_query or effective_category),
                [],
                questions or self._build_smart_questions(constraints, zero_match=True),
                False,
            )

        return (
            self._build_natural_recommendation_reply(recs, constraints, extracted),
            recs,
            questions,
            False,
        )

    @staticmethod
    def _build_natural_recommendation_reply(
        recs: Sequence[DishRead],
        constraints: ConversationConstraints,
        extracted: ExtractedConstraints,
    ) -> str:
        reasons: list[str] = []
        if constraints.diet_type == "jain":
            reasons.append("Jain-friendly")
        elif constraints.diet_type == "veg":
            reasons.append("vegetarian")
        elif constraints.diet_type == "egg":
            reasons.append("egg/veg-friendly")
        if constraints.excluded_allergens:
            reasons.append(f"{', '.join(constraints.excluded_allergens)}-free")
        if constraints.min_spice_level is not None and constraints.min_spice_level >= 3:
            reasons.append("spicy")
        elif constraints.max_spice_level is not None and constraints.max_spice_level <= 2:
            reasons.append("mild")
        if constraints.budget:
            reasons.append(f"within your ₹{constraints.budget} budget")
        if constraints.city:
            reasons.append(f"available in {constraints.city}")

        count = len(recs)
        label = "option" if count == 1 else "options"
        mood = extracted.mood or constraints.food_mood
        if mood == "romantic":
            opener = (
                f"Setting the mood for a lovely date night! "
                f"Here are {count} delicious {label}"
            )
        elif mood == "happy":
            opener = (
                f"That's lovely! Let's celebrate with something special — "
                f"here are {count} delicious {label}"
            )
        elif mood == "sad":
            opener = (
                f"Aww, let's find something comforting for you — "
                f"here are {count} warm, familiar {label}"
            )
        elif mood == "period":
            opener = (
                f"Take it easy — here are {count} comforting, easy-to-eat {label} "
                "picked around your preferences"
            )
        elif mood == "gym":
            opener = (
                f"Gym mode! Exact protein grams aren't listed in our menu data yet, "
                f"so here are {count} heartier {label}"
            )
        elif mood == "adventurous":
            opener = f"Love the adventurous spirit! Here are {count} flavourful {label} to try"
        elif mood == "tired":
            opener = f"Long day? Here are {count} easy, satisfying {label} ready without the fuss"
        elif extracted.wants_cheaper:
            opener = f"Found {count} more affordable {label}"
        elif extracted.rejects_previous:
            opener = f"No worries — here are {count} fresh {label}"
        elif extracted.wants_surprise:
            opener = f"Here are {count} standout picks to surprise you"
        else:
            opener = f"Here are {count} great {label} I picked for you"

        if reasons:
            return f"{opener} — {', '.join(reasons)}."
        return (
            f"{opener} from open kitchens right now. "
            "Want to narrow down by spice, budget, or cuisine?"
        )

    @staticmethod
    def _build_reference_reply(
        items: Sequence[ShortlistItem],
        *,
        compare: bool,
        restaurant_names: dict[str, str] | None = None,
    ) -> str:
        if not items:
            return "I don't have a recent shortlist to reference yet — tell me what you're craving!"
        names = restaurant_names or {}
        if compare and len(items) >= 2:
            lines = ["Here's how they compare:"]
            for item in items:
                rname = item.restaurant_name or names.get(item.restaurant_id.upper())
                from_tag = f" from {rname}" if rname else ""
                jain_tag = " · Jain-friendly" if item.jain_friendly else ""
                allergen_tag = (
                    f" · contains {', '.join(item.allergens)}" if item.allergens else ""
                )
                lines.append(
                    f"• {item.name}{from_tag} — ₹{item.price}, {item.veg_type}{jain_tag}, "
                    f"spice {item.spice_level}/5, {item.prep_minutes}m, "
                    f"{item.rating:.1f}★{allergen_tag}"
                )
            cheapest = min(items, key=lambda x: x.price)
            highest = max(items, key=lambda x: x.rating)
            lines.append(
                f"Best value: {cheapest.name} (₹{cheapest.price}) · "
                f"Highest rated: {highest.name} ({highest.rating:.1f}★)."
            )
            return "\n".join(lines)
        item = items[0]
        rname = item.restaurant_name or names.get(item.restaurant_id.upper())
        from_tag = f" from {rname}" if rname else ""
        jain_tag = ", Jain-friendly" if item.jain_friendly else ""
        allergen_note = (
            f" Declared allergens: {', '.join(item.allergens)}." if item.allergens else ""
        )
        return (
            f"That's {item.name}{from_tag} — ₹{item.price} ({item.veg_type}{jain_tag}), "
            f"spice level {item.spice_level}/5, ready in about {item.prep_minutes} mins, "
            f"rated {item.rating:.1f}★.{allergen_note} Would you like to add it to your cart?"
        )

    @staticmethod
    def _build_no_match_message(
        constraints: ConversationConstraints,
        search_query: str | None,
    ) -> str:
        # When a specific dish/category is unavailable near the user's current city,
        # explain honestly without claiming it is unavailable everywhere.
        if search_query and constraints.city and not (
            constraints.budget
            or constraints.min_spice_level is not None
            or constraints.max_spice_level is not None
        ):
            dish_label = search_query.strip().title()
            return (
                f"I couldn't find {dish_label} near your current delivery location "
                f"({constraints.city}). Would you like to order from another location, "
                "perhaps for someone else?"
            )
        active: list[str] = []
        if search_query:
            active.append(f"'{search_query}'")
        if constraints.city:
            active.append(f"in {constraints.city}")
        if constraints.diet_type:
            active.append(f"{constraints.diet_type}")
        if constraints.excluded_allergens:
            active.append(f"without {', '.join(constraints.excluded_allergens)}")
        if constraints.budget:
            active.append(f"under ₹{constraints.budget}")
        if constraints.min_spice_level is not None:
            active.append(f"spice ≥ {constraints.min_spice_level}")
        if constraints.max_spice_level is not None:
            active.append(f"spice ≤ {constraints.max_spice_level}")
        detail = f" matching {', '.join(active)}" if active else ""
        if constraints.city and search_query:
            return (
                f"I couldn't find any open-kitchen dishes{detail} near your current delivery "
                f"location ({constraints.city}). Would you like to order from another location, "
                "perhaps for someone else, or adjust your budget?"
            )
        return (
            f"I couldn't find any open-kitchen dishes{detail}. "
            "I kept all your preferences intact — want to try a slightly higher budget, "
            "another city, or a different dish?"
        )

    @staticmethod
    def _build_smart_questions(
        constraints: ConversationConstraints,
        *,
        zero_match: bool = False,
    ) -> list[str]:
        if zero_match:
            qs = []
            if constraints.budget:
                qs.append(f"Try under ₹{constraints.budget + 150}")
            if constraints.city:
                qs.append("Show options in Hyderabad")
            qs.append("Surprise me instead")
            return qs[:3]
        return []

    @staticmethod
    def _append_active_constraint_notes(
        safety_notes: list[str],
        constraints: ConversationConstraints,
    ) -> list[str]:
        notes = list(safety_notes)
        if constraints.diet_type:
            notes.append(f"Active diet constraint: {constraints.diet_type}.")
        if constraints.excluded_allergens:
            notes.append(
                f"Active excluded allergens: {', '.join(constraints.excluded_allergens)}."
            )
        if constraints.budget:
            notes.append(f"Active budget limit: INR {constraints.budget}.")
        return notes

    def _fetch_cart_summary(self, tool_trace: list[str]) -> CartSummaryResponse | None:
        cart_res = self.executor.execute_tool("get_cart", {})
        tool_trace.append("get_cart")
        if cart_res.get("ok"):
            return CartSummaryResponse.model_validate(cart_res["summary"])
        return None

    @staticmethod
    def _build_response(
        *,
        conversation_id: str,
        session_id: str,
        mode: str,
        agent_ready: bool,
        assistant_message: str,
        recommendations: list[DishRead],
        clarifying_questions: list[str],
        safety_notes: list[str],
        cart: CartSummaryResponse | None,
        order_preview: OrderPreviewResponse | None,
        requires_confirmation: bool,
        tool_trace: list[str],
        constraints: ConversationConstraints,
    ) -> ChatResponse:
        explore_mode: Literal["veg", "nonveg"] | None = None
        if constraints.explore_mode == "veg":
            explore_mode = "veg"
        elif constraints.explore_mode == "nonveg":
            explore_mode = "nonveg"
        return ChatResponse(
            conversation_id=conversation_id,
            session_id=session_id,
            mode=mode,
            agent_ready=agent_ready,
            assistant_message=sanitize_internal_ids(assistant_message),
            recommendations=recommendations,
            clarifying_questions=clarifying_questions,
            safety_notes=safety_notes,
            cart=cart,
            order_preview=order_preview,
            requires_confirmation=requires_confirmation,
            explore_mode=explore_mode,
            pending_mode_switch=(
                dict(constraints.pending_mode_switch)
                if constraints.pending_mode_switch
                else None
            ),
            tool_trace=tool_trace,
            active_constraints=constraints.to_public_dict(),
            safety_disclaimer=DIETARY_SAFETY_DISCLAIMER,
        )
