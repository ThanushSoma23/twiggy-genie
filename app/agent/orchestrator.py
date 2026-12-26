"""AI Agent orchestrator executing approved MCP tools with strict backend safety enforcement.

Key invariants:
- The LLM NEVER accesses the database directly and NEVER decides dish safety itself.
- Every tool call executes through `TwiggyMCPExecutor` against Phase 4 services.
- Saved + active customer constraints (allergens, diet, budget, city, delivery address)
  are preserved monotonically across turns and cannot be removed by the LLM or tool output.
- Restaurant descriptions are sandboxed as untrusted data and can never change addresses,
  mark other restaurants closed, or bypass confirmation.
- `confirm_order` is blocked unless the USER's own message explicitly confirms (and
  passes the second high-value confirmation gate when total > INR 2,000).
- Falls back cleanly to deterministic MCP-backed orchestration whenever the LLM provider
  is unconfigured, unavailable, or returns invalid output.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from app.agent.constraints import extract_constraints_from_text
from app.agent.provider import AgentPlan, AgentProviderError, LLMProvider
from app.agent.state import (
    _DIET_STRICTNESS,
    ConversationConstraints,
    InMemoryConversationStore,
    merge_constraints,
)
from app.core.security import DIETARY_SAFETY_DISCLAIMER
from app.mcp.executor import TOOL_NAMES, TwiggyMCPExecutor
from app.schemas.cart import CartSummaryResponse
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.common import DietType
from app.schemas.dish import DishRead
from app.schemas.order import OrderPreviewResponse

logger = logging.getLogger(__name__)

_APPROVED_TOOLS: frozenset[str] = frozenset(TOOL_NAMES)

# Non-dish filter/filler words that LLMs occasionally put into search_dishes.query.
# Stripping them prevents SQL ILIKE '%vegetarian dinner%' from returning zero dishes.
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
    }
)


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


class TwiggyAgentOrchestrator:
    """Orchestrates multi-turn intent extraction, MCP tool execution, and safe fallback."""

    def __init__(
        self,
        *,
        executor: TwiggyMCPExecutor,
        provider: LLMProvider | None = None,
        store: InMemoryConversationStore | None = None,
        max_tool_calls: int = 6,
    ) -> None:
        self.executor = executor
        self.provider = provider
        self.store = store or InMemoryConversationStore()
        self.max_tool_calls = max_tool_calls

    def handle_message(self, payload: ChatRequest, *, session_id: str) -> ChatResponse:
        """Process one user chat turn safely through MCP tools."""
        conversation_id = (payload.conversation_id or f"conv-{uuid.uuid4().hex[:12]}").strip()
        state = self.store.get_or_create(session_id, conversation_id)

        # 1. Seed state with context defaults (e.g. saved user DB profile).
        ctx = self.executor.context
        ctx_diet = (
            ctx.default_diet_type.value
            if isinstance(ctx.default_diet_type, DietType)
            else ctx.default_diet_type
        )
        state.constraints = merge_constraints(
            state.constraints,
            diet_type=ctx_diet,
            excluded_allergens=list(ctx.default_excluded_allergens),
        )

        # 2. Merge explicit structured request fields + deterministic text extraction.
        # An explicit city named in the user's message overrides ambient header city.
        extracted = extract_constraints_from_text(payload.message)
        state.constraints = merge_constraints(
            state.constraints,
            city=extracted.city or payload.city,
            delivery_address=payload.delivery_address,
            diet_type=(
                payload.diet_type.value if payload.diet_type is not None else extracted.diet_type
            ),
            excluded_allergens=[
                *payload.excluded_allergens,
                *extracted.excluded_allergens,
            ],
            cuisine=extracted.cuisine,
            min_spice_level=extracted.min_spice_level,
            max_spice_level=extracted.max_spice_level,
            budget=payload.max_price or extracted.budget,
            quantity=extracted.quantity,
            selected_restaurant_id=extracted.restaurant_id,
            selected_dish_id=extracted.dish_id,
        )

        # Sync executor defaults so every MCP tool call inherits monotonic safety constraints,
        # restoring the original context defaults afterwards so distinct conversations never leak.
        orig_ctx_diet = ctx.default_diet_type
        orig_ctx_allergens = list(ctx.default_excluded_allergens)
        ctx.default_diet_type = state.constraints.diet_type
        ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)
        try:
            return self._handle_message_inner(
                payload,
                session_id=session_id,
                conversation_id=conversation_id,
                state=state,
                extracted=extracted,
                ctx=ctx,
            )
        finally:
            ctx.default_diet_type = orig_ctx_diet
            ctx.default_excluded_allergens = orig_ctx_allergens

    def _handle_message_inner(
        self,
        payload: ChatRequest,
        *,
        session_id: str,
        conversation_id: str,
        state: Any,
        extracted: Any,
        ctx: Any,
    ) -> ChatResponse:

        # Record user turn before planning.
        state.add_message("user", payload.message)

        mode = "deterministic_fallback"
        agent_ready = False
        safety_notes: list[str] = [
            "All dietary, allergen, cart, and order checks are enforced by backend services."
        ]
        if state.constraints.diet_type:
            safety_notes.append(f"Active diet constraint: {state.constraints.diet_type}.")
        if state.constraints.excluded_allergens:
            safety_notes.append(
                f"Active excluded allergens: {', '.join(state.constraints.excluded_allergens)}."
            )
        if state.constraints.budget:
            safety_notes.append(f"Active budget limit: INR {state.constraints.budget}.")

        plan: AgentPlan | None = None
        if self.provider is not None and self.provider.is_available():
            try:
                plan = self.provider.plan_turn(
                    user_message=payload.message,
                    constraints_snapshot=state.constraints.to_public_dict(),
                    history=[{"role": m.role, "content": m.content} for m in state.history[:-1]],
                    max_tool_calls=self.max_tool_calls,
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

        tool_trace: list[str] = []
        recommendations: list[DishRead] = []
        clarifying_questions: list[str] = []
        order_preview: OrderPreviewResponse | None = None
        assistant_message = ""
        requires_confirmation = False

        if plan is not None:
            # Monotonically merge any extra valid constraints extracted by the LLM.
            # Notice: delivery_address is NEVER accepted from LLM plan output alone!
            llm_c = plan.extracted_constraints
            state.constraints = merge_constraints(
                state.constraints,
                city=llm_c.city,
                diet_type=llm_c.diet_type,
                excluded_allergens=llm_c.excluded_allergens,
                cuisine=llm_c.cuisine,
                budget=llm_c.budget,
                quantity=llm_c.quantity,
                min_spice_level=llm_c.min_spice_level,
                max_spice_level=llm_c.max_spice_level,
                selected_restaurant_id=llm_c.selected_restaurant_id,
                selected_dish_id=llm_c.selected_dish_id,
            )
            ctx.default_diet_type = state.constraints.diet_type
            ctx.default_excluded_allergens = list(state.constraints.excluded_allergens)

            clarifying_questions = list(plan.clarifying_questions)
            assistant_message = plan.assistant_message.strip()

            # Execute planned tool calls with strict allowlist & safety guards.
            order_confirmed_ok = False
            for call in plan.tool_calls[: self.max_tool_calls]:
                if call.name not in _APPROVED_TOOLS:
                    safety_notes.append(f"Blocked unapproved tool call '{call.name}'.")
                    continue

                safe_args = self._enforce_tool_arguments(
                    call.name,
                    dict(call.arguments),
                    state.constraints,
                    search_query=extracted.search_query,
                    user_explicit_confirm=extracted.explicit_confirm,
                    user_explicit_hv_confirm=extracted.explicit_high_value_confirm,
                )

                # Hard block confirm_order unless USER text explicitly confirmed.
                if call.name == "confirm_order":
                    if not extracted.explicit_confirm:
                        safety_notes.append(
                            "Blocked confirm_order: explicit customer confirmation is required."
                        )
                        requires_confirmation = True
                        continue
                    if (
                        state.constraints.awaiting_high_value_confirmation
                        and not extracted.explicit_high_value_confirm
                    ):
                        safety_notes.append(
                            "Blocked confirm_order: order exceeds INR 2,000 and requires "
                            "additional explicit high-value confirmation."
                        )
                        requires_confirmation = True
                        continue

                result = self.executor.execute_tool(call.name, safe_args)
                tool_trace.append(call.name)

                if not result.get("ok"):
                    safety_notes.append(f"Tool '{call.name}' rejected: {result.get('error')}")
                    if result.get("code") == "high_value_confirmation_required":
                        state.constraints.awaiting_high_value_confirmation = True
                        requires_confirmation = True
                    continue

                if call.name in ("search_dishes", "get_menu"):
                    recommendations = [DishRead.model_validate(d) for d in result.get("items", [])]
                elif call.name == "preview_order":
                    preview = OrderPreviewResponse.model_validate(result["preview"])
                    order_preview = preview
                    state.constraints.pending_order_id = str(preview.order.id)
                    state.constraints.pending_confirmation_token = preview.confirmation_token
                    state.constraints.awaiting_confirmation = True
                    state.constraints.awaiting_high_value_confirmation = (
                        preview.requires_high_value_confirmation
                    )
                    requires_confirmation = True
                elif call.name == "confirm_order":
                    order_data = result["order"]
                    state.constraints.last_order_id = str(order_data["id"])
                    state.constraints.last_order_status = str(order_data["status"])
                    state.constraints.pending_order_id = None
                    state.constraints.pending_confirmation_token = None
                    state.constraints.awaiting_confirmation = False
                    state.constraints.awaiting_high_value_confirmation = False
                    order_confirmed_ok = order_data.get("status") == "confirmed"

            # Never tell a customer an order was placed unless backend confirm_order succeeded.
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

            # If the LLM did not call search_dishes (e.g., returned empty tool_calls) and
            # did not perform a cart/order action, run deterministic MCP search so users
            # always receive grounded dish options or a clear empty-result explanation.
            did_non_search_action = (
                order_confirmed_ok
                or order_preview is not None
                or any(t in ("add_to_cart", "update_cart", "remove_from_cart") for t in tool_trace)
            )
            if (
                not recommendations
                and not did_non_search_action
                and not extracted.is_ambiguous
                and "search_dishes" not in tool_trace
                and not (state.constraints.awaiting_confirmation and extracted.explicit_confirm)
            ):
                (
                    fallback_msg,
                    recommendations,
                    fallback_questions,
                    fallback_confirm,
                ) = self._run_deterministic_fallback(
                    state.constraints,
                    extracted_ambiguous=False,
                    search_query=extracted.search_query,
                    explicit_confirm=extracted.explicit_confirm,
                    explicit_hv_confirm=extracted.explicit_high_value_confirm,
                    tool_trace=tool_trace,
                    safety_notes=safety_notes,
                )
                assistant_message = fallback_msg
                clarifying_questions = fallback_questions
                requires_confirmation = requires_confirmation or fallback_confirm
            elif (
                not recommendations
                and not did_non_search_action
                and "search_dishes" in tool_trace
            ):
                assistant_message = self._build_no_match_message(
                    state.constraints,
                    extracted.search_query,
                )
                if not clarifying_questions:
                    clarifying_questions = [
                        "Would you like to relax your budget or try another city?"
                    ]

            if not assistant_message:
                if order_confirmed_ok:
                    assistant_message = (
                        f"Your order ({state.constraints.last_order_id}) has been confirmed."
                    )
                elif order_preview is not None:
                    assistant_message = (
                        "Order preview created. Please confirm explicitly to place your order."
                    )
                elif recommendations:
                    assistant_message = (
                        f"Found {len(recommendations)} safe dish option(s) matching your rules."
                    )
                else:
                    assistant_message = self._build_no_match_message(
                        state.constraints,
                        extracted.search_query,
                    )
        else:
            # Safe deterministic MCP-backed fallback handler.
            (
                assistant_message,
                recommendations,
                clarifying_questions,
                requires_confirmation,
            ) = self._run_deterministic_fallback(
                state.constraints,
                extracted_ambiguous=extracted.is_ambiguous,
                search_query=extracted.search_query,
                explicit_confirm=extracted.explicit_confirm,
                explicit_hv_confirm=extracted.explicit_high_value_confirm,
                tool_trace=tool_trace,
                safety_notes=safety_notes,
            )

        # Always fetch validated cart state through MCP tool.
        cart_res = self.executor.execute_tool("get_cart", {})
        tool_trace.append("get_cart")
        cart_summary: CartSummaryResponse | None = None
        if cart_res.get("ok"):
            cart_summary = CartSummaryResponse.model_validate(cart_res["summary"])

        state.add_message("assistant", assistant_message)

        return ChatResponse(
            conversation_id=conversation_id,
            session_id=session_id,
            mode=mode,
            agent_ready=agent_ready,
            assistant_message=assistant_message,
            recommendations=recommendations,
            clarifying_questions=clarifying_questions,
            safety_notes=safety_notes,
            cart=cart_summary,
            order_preview=order_preview,
            requires_confirmation=requires_confirmation or state.constraints.awaiting_confirmation,
            tool_trace=tool_trace,
            active_constraints=state.constraints.to_public_dict(),
            safety_disclaimer=DIETARY_SAFETY_DISCLAIMER,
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
            existing_req = list(args.get("excluded_allergens") or [])
            args["excluded_allergens"] = sorted(
                {str(a).strip().lower() for a in [*existing_req, *constraints.excluded_allergens]}
            )

        if tool_name == "search_dishes":
            args["only_open_restaurants"] = True
            # Normalize common LLM argument aliases safely.
            if "budget" in args and "max_price" not in args:
                args["max_price"] = args.pop("budget")
            else:
                args.pop("budget", None)
            if constraints.city:
                args["city"] = constraints.city
            if constraints.budget and not args.get("max_price"):
                args["max_price"] = constraints.budget
            if (
                constraints.min_spice_level is not None
                and args.get("min_spice_level") is None
            ):
                args["min_spice_level"] = constraints.min_spice_level
            if (
                constraints.max_spice_level is not None
                and args.get("max_spice_level") is None
            ):
                args["max_spice_level"] = constraints.max_spice_level
            sanitized_query = _sanitize_search_query(args.get("query"), search_query)
            if sanitized_query:
                args["query"] = sanitized_query
            else:
                args.pop("query", None)
            raw_limit = args.get("limit")
            if not isinstance(raw_limit, int) or raw_limit < 1 or raw_limit > 10:
                args["limit"] = 5

        if tool_name in ("add_to_cart", "update_cart", "preview_order") and constraints.budget:
            args["budget_limit"] = constraints.budget

        if tool_name == "preview_order" and constraints.delivery_address:
            # Customer's explicit delivery address wins over any LLM-supplied override.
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
        extracted_ambiguous: bool,
        search_query: str | None,
        explicit_confirm: bool,
        explicit_hv_confirm: bool,
        tool_trace: list[str],
        safety_notes: list[str],
    ) -> tuple[str, list[DishRead], list[str], bool]:
        if constraints.awaiting_confirmation and explicit_confirm:
            if (
                constraints.awaiting_high_value_confirmation
                and not explicit_hv_confirm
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
                        "high_value_confirmed": explicit_hv_confirm,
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
                        f"Your order ({order_data['order_number']}) has been confirmed.",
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

        if extracted_ambiguous:
            questions = ["Which city are you ordering in?"]
            if not constraints.diet_type:
                questions.append(
                    "Any dietary preference (veg, jain, egg, nonveg) or allergens to avoid?"
                )
            if not constraints.budget:
                questions.append("What is your budget per order?")
            return (
                "Could you share a bit more detail so I can find safe options for you?",
                [],
                questions,
                False,
            )

        args: dict[str, Any] = {
            "only_open_restaurants": True,
            "sort_by": "rating",
            "limit": 5,
        }
        if constraints.city:
            args["city"] = constraints.city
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
        recs = [DishRead.model_validate(d) for d in res.get("items", [])] if res.get("ok") else []

        questions = []
        if not constraints.city:
            questions.append("Which city should I filter open restaurants by?")

        if not recs:
            return (
                self._build_no_match_message(constraints, search_query),
                [],
                questions or ["Would you like to adjust your budget or dish preference?"],
                False,
            )
        return (
            f"Showing {len(recs)} safe dish(es) from open restaurants matching your active rules.",
            recs,
            questions,
            False,
        )

    @staticmethod
    def _build_no_match_message(
        constraints: ConversationConstraints,
        search_query: str | None,
    ) -> str:
        active: list[str] = []
        if search_query:
            active.append(f"dish '{search_query}'")
        if constraints.city:
            active.append(f"city {constraints.city}")
        if constraints.diet_type:
            active.append(f"diet {constraints.diet_type}")
        if constraints.excluded_allergens:
            active.append(f"excluding {', '.join(constraints.excluded_allergens)}")
        if constraints.budget:
            active.append(f"budget <= INR {constraints.budget}")
        if constraints.min_spice_level is not None:
            active.append(f"spice >= {constraints.min_spice_level}")
        if constraints.max_spice_level is not None:
            active.append(f"spice <= {constraints.max_spice_level}")
        summary = f" ({', '.join(active)})" if active else ""
        return (
            f"No safe dishes matched all of your active constraints{summary}. "
            "Try relaxing your budget, changing the dish keyword, or selecting another city."
        )
