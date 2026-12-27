"""Regression tests for multi-restaurant cart, bidirectional mode switching, and strict search."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.services.cart_service import CartService
from app.services.order_service import OrderService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orchestrator(
    session: Session,
    *,
    store: InMemoryConversationStore | None = None,
    session_key: str = "fix3-sess-1",
    profile_excluded_allergens: list[str] | None = None,
) -> TwiggyAgentOrchestrator:
    ctx = ToolExecutionContext(
        session_key=session_key,
        default_excluded_allergens=list(profile_excluded_allergens or []),
        _bound_session=session,
    )
    return TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=None,
        store=store or InMemoryConversationStore(),
        profile_excluded_allergens=profile_excluded_allergens,
    )


def test_multi_restaurant_cart_mixed_diet_totals_checkout_and_idempotency(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    open_rests = (
        sqlite_session.query(Restaurant)
        .filter(Restaurant.is_open.is_(True))
        .order_by(Restaurant.id.asc())
        .limit(2)
        .all()
    )
    assert len(open_rests) == 2
    r1, r2 = open_rests

    veg_d = (
        sqlite_session.query(Dish)
        .filter(
            Dish.restaurant_id == r1.id,
            Dish.veg_type == "veg",
            Dish.is_available.is_(True),
        )
        .first()
    )
    nonveg_d = (
        sqlite_session.query(Dish)
        .filter(
            Dish.restaurant_id == r2.id,
            Dish.veg_type == "nonveg",
            Dish.is_available.is_(True),
        )
        .first()
    )
    if nonveg_d is None:
        nonveg_d = (
            sqlite_session.query(Dish)
            .filter(
                Dish.restaurant_id == r2.id,
                Dish.is_available.is_(True),
            )
            .first()
        )
    assert veg_d is not None and nonveg_d is not None

    user = User(
        full_name="Multi Rest User",
        default_city="Bengaluru",
        default_address="100 Feet Road, Bengaluru",
    )
    sqlite_session.add(user)
    sqlite_session.commit()
    sqlite_session.refresh(user)

    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session, high_value_order_threshold=5000)

    # Add items from two different restaurants into ONE cart with quantities preserved.
    cart_svc.add_item(f"user:{user.id}", veg_d.id, quantity=2, user_id=user.id)
    cart = cart_svc.add_item(f"user:{user.id}", nonveg_d.id, quantity=3, user_id=user.id)
    assert cart.restaurant_id is None
    assert {i.dish_id: i.quantity for i in cart.items} == {veg_d.id: 2, nonveg_d.id: 3}

    # Totals reflect ALL items across both restaurants.
    report = cart_svc.revalidate_cart(cart)
    expected_subtotal = Decimal(veg_d.price) * 2 + Decimal(nonveg_d.price) * 3
    assert report.valid is True
    assert report.subtotal == expected_subtotal
    assert set(report.restaurant_ids) == {r1.id, r2.id}

    # Separate user's cart stays completely isolated.
    other_cart = cart_svc.get_cart("user:other-isolated")
    assert other_cart.items == []

    # Multi-restaurant checkout preview produces separate restaurant orders under one group.
    preview = order_svc.preview_order(
        f"user:{user.id}",
        user_id=user.id,
        delivery_address="100 Feet Road, Bengaluru",
    )
    assert preview.is_multi_restaurant is True
    assert preview.groups is not None and len(preview.groups) == 2
    assert preview.combined_subtotal == expected_subtotal
    assert {g.order.restaurant_id for g in preview.groups} == {r1.id, r2.id}

    # Confirming confirms BOTH restaurant orders atomically and clears/archives cart once.
    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-multi-rest-001",
        user_confirmed=True,
        high_value_confirmed=preview.requires_high_value_confirmation,
        user_id=user.id,
        session_key=f"user:{user.id}",
    )
    assert confirmed.replayed is False
    assert confirmed.orders is not None and len(confirmed.orders) == 2
    assert all(o.status == "confirmed" for o in confirmed.orders)

    # Idempotent replay returns ALL confirmed orders without creating duplicates.
    replayed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-multi-rest-001",
        user_confirmed=True,
        high_value_confirmed=preview.requires_high_value_confirmation,
        user_id=user.id,
        session_key=f"user:{user.id}",
    )
    assert replayed.replayed is True
    assert replayed.orders is not None and len(replayed.orders) == 2


def test_bidirectional_mode_switching_matrix(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store, profile_excluded_allergens=["peanut"])

    # Veg mode: meat dishes automatically switch temporary exploration mode to Non-Veg.
    for query in ("chicken biryani", "butter chicken", "mutton biryani"):
        res = orch.handle_message(
            ChatRequest(
                message=f"I want {query}",
                conversation_id=f"v-{query}",
                explore_mode="veg",
            ),
            session_id="fix3-sess-1",
        )
        assert res.explore_mode == "nonveg", f"Expected auto-switch to nonveg for '{query}'"
        assert res.pending_mode_switch is None
        assert res.recommendations
        assert all(query in d.name.lower() for d in res.recommendations)

    # Veg mode: veg dishes remain Veg without switching.
    for query in ("paneer butter masala", "paneer tikka", "vegetarian biryani"):
        res = orch.handle_message(
            ChatRequest(
                message=f"I want {query}",
                conversation_id=f"vn-{query}",
                explore_mode="veg",
            ),
            session_id="fix3-sess-1",
        )
        assert res.explore_mode == "veg"
        assert res.pending_mode_switch is None
        assert all(d.veg_type.value == "veg" for d in res.recommendations)

    # Non-Veg mode: veg dishes automatically switch temporary exploration mode to Veg.
    for query in ("paneer", "dal makhani", "vegetable biryani"):
        res = orch.handle_message(
            ChatRequest(
                message=f"I want {query}",
                conversation_id=f"nv-{query}",
                explore_mode="nonveg",
            ),
            session_id="fix3-sess-1",
        )
        assert res.explore_mode == "veg", f"Expected auto-switch to veg for '{query}'"
        assert res.pending_mode_switch is None
        assert all(d.veg_type.value == "veg" for d in res.recommendations)

    # Exact reported flow:
    # Butter Chicken -> Under 250 -> Make it spicy -> Paneer Butter Masala
    t1 = orch.handle_message(
        ChatRequest(
            message="butter chicken",
            city="Bengaluru",
            conversation_id="repro-bc-pbm",
            explore_mode="nonveg",
        ),
        session_id="fix3-sess-1",
    )
    assert t1.explore_mode == "nonveg"
    assert t1.recommendations
    assert all("butter chicken" in d.name.lower() for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="under 250",
            city="Bengaluru",
            conversation_id="repro-bc-pbm",
            explore_mode="nonveg",
        ),
        session_id="fix3-sess-1",
    )
    assert all("butter chicken" in d.name.lower() for d in t2.recommendations)
    assert all(int(d.price) <= 250 for d in t2.recommendations)

    t3 = orch.handle_message(
        ChatRequest(
            message="make it spicy",
            city="Bengaluru",
            conversation_id="repro-bc-pbm",
            explore_mode="nonveg",
        ),
        session_id="fix3-sess-1",
    )
    assert all("butter chicken" in d.name.lower() for d in t3.recommendations)
    assert all(int(d.price) <= 250 for d in t3.recommendations)
    assert all(d.spice_level >= 3 for d in t3.recommendations)

    t4 = orch.handle_message(
        ChatRequest(
            message="paneer butter masala",
            city="Bengaluru",
            conversation_id="repro-bc-pbm",
            explore_mode="nonveg",
        ),
        session_id="fix3-sess-1",
    )
    assert t4.explore_mode == "veg"
    assert t4.pending_mode_switch is None
    # Switching to a new explicit dish clears the previous search's temporary ₹250 budget
    # while preserving global allergens ("peanut") and updating the active dish query.
    assert t4.active_constraints["budget"] is None
    assert t4.active_constraints["last_search_query"] == "paneer butter masala"
    assert "peanut" in t4.active_constraints["excluded_allergens"]
    assert t4.recommendations
    assert all("paneer butter masala" in d.name.lower() for d in t4.recommendations)
    assert all("butter chicken" not in d.name.lower() for d in t4.recommendations)
    assert all("peanut" not in [a.lower() for a in d.allergens] for d in t4.recommendations)

    # Non-Veg mode: meat dishes remain Non-Veg without switching (fish curry has 0 DB matches).
    for query in ("chicken biryani", "butter chicken", "fish curry"):
        res = orch.handle_message(
            ChatRequest(
                message=f"I want {query}",
                conversation_id=f"nvn-{query}",
                explore_mode="nonveg",
            ),
            session_id="fix3-sess-1",
        )
        assert res.explore_mode == "nonveg"
        assert res.pending_mode_switch is None
        if query == "fish curry":
            assert res.recommendations == []


def test_strict_dish_intent_and_followup_preservation(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    # 1. Paneer returns ONLY paneer dishes (never Dabeli/Pav Bhaji/Rasmalai).
    paneer = orch.handle_message(
        ChatRequest(message="paneer", conversation_id="s-paneer", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert paneer.recommendations
    assert all("paneer" in d.name.lower() for d in paneer.recommendations)

    # Follow-up "Make it spicy" preserves paneer intent!
    spicy_paneer = orch.handle_message(
        ChatRequest(message="Make it spicy", conversation_id="s-paneer", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert all("paneer" in d.name.lower() for d in spicy_paneer.recommendations)
    assert all(d.spice_level >= 3 for d in spicy_paneer.recommendations)

    # 2. Chicken biryani returns ONLY chicken biryani.
    cb = orch.handle_message(
        ChatRequest(
            message="chicken biryani",
            conversation_id="s-cb",
            explore_mode="nonveg",
        ),
        session_id="fix3-sess-1",
    )
    assert cb.recommendations
    assert all("chicken biryani" in d.name.lower() for d in cb.recommendations)

    # 3. Breakfast returns ONLY breakfast dishes; follow-up "Under 200" preserves breakfast!
    bf = orch.handle_message(
        ChatRequest(message="Show me breakfast", conversation_id="s-bf", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    bf_kws = ("dosa", "idli", "vada", "upma", "paratha", "poha", "uttapam")
    assert bf.recommendations
    assert all(any(k in d.name.lower() for k in bf_kws) for d in bf.recommendations)

    bf_budget = orch.handle_message(
        ChatRequest(message="Under 200", conversation_id="s-bf", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert all(any(k in d.name.lower() for k in bf_kws) for d in bf_budget.recommendations)
    assert all(int(d.price) <= 200 for d in bf_budget.recommendations)

    # 4. Desserts returns ONLY desserts.
    desserts = orch.handle_message(
        ChatRequest(message="desserts", conversation_id="s-des", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    des_kws = ("brownie", "gulab jamun", "rasmalai", "custard", "chikki", "kheer", "halwa", "cake")
    assert desserts.recommendations
    assert all(any(k in d.name.lower() for k in des_kws) for d in desserts.recommendations)

    # 5. Chocolate dessert: in Veg mode all chocolate brownies contain egg so return [] truthfully;
    # in Non-Veg mode return ONLY chocolate desserts.
    choc_veg = orch.handle_message(
        ChatRequest(message="chocolate dessert", conversation_id="s-choc-veg", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert choc_veg.recommendations == []
    choc = orch.handle_message(
        ChatRequest(message="chocolate dessert", conversation_id="s-choc", explore_mode="nonveg"),
        session_id="fix3-sess-1",
    )
    assert choc.recommendations
    assert all("chocolate" in d.name.lower() for d in choc.recommendations)

    # 6. Empty search ("pizza") returns NO unrelated cards.
    empty = orch.handle_message(
        ChatRequest(message="pizza", conversation_id="s-empty", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert empty.recommendations == []

    # 7. "Surprise me" still allows broad open-ended recommendations.
    surprise = orch.handle_message(
        ChatRequest(message="surprise me", conversation_id="s-paneer", explore_mode="veg"),
        session_id="fix3-sess-1",
    )
    assert surprise.recommendations


def test_zero_result_turn_isolated_from_prior_conversation_dishes(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Zero-result turns must pass empty history/shortlist and block prior dish leaks."""
    from typing import Any

    from app.agent.provider import AgentPlan, LLMProvider

    class _ZeroMatchSpyProvider(LLMProvider):
        provider_name = "zero_match_spy"

        def __init__(self) -> None:
            self.calls: list[dict[str, Any]] = []
            self.turn = 0

        def is_available(self) -> bool:
            return True

        def plan_turn(
            self,
            *,
            user_message: str,
            constraints_snapshot: dict[str, Any],
            history: list[dict[str, str]],
            max_tool_calls: int = 6,
        ) -> AgentPlan:
            self.turn += 1
            return AgentPlan(intent="search", tool_calls=[])

        def synthesize_reply(
            self,
            *,
            user_message: str,
            intent: str,
            constraints_snapshot: dict[str, Any],
            verified_dishes: list[dict[str, Any]],
            referenced_dishes: list[dict[str, Any]],
            history: list[dict[str, str]],
            order_confirmed: bool = False,
            extra_note: str | None = None,
        ) -> str | None:
            self.calls.append(
                {
                    "user_message": user_message,
                    "history": list(history),
                    "verified_dishes": list(verified_dishes),
                    "has_last_recs": "last_recommendations" in constraints_snapshot,
                }
            )
            if "pizza" in user_message.lower():
                # Simulate an LLM trying to leak a prior breakfast dish on a zero-match turn.
                return (
                    "No pizza available, how about Medu Vada from Sweet Corner 85 "
                    "or Idli Sambar instead?"
                )
            return "Here are some great vegetarian breakfast options!"

    _seed(sqlite_session, dataset_dir)
    spy = _ZeroMatchSpyProvider()
    ctx = ToolExecutionContext(session_key="zm-s", _bound_session=sqlite_session)
    orch = TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=spy,
        store=InMemoryConversationStore(),
    )

    t1 = orch.handle_message(
        ChatRequest(
            message="Show me breakfast in Bengaluru",
            conversation_id="zm-1",
            explore_mode="veg",
        ),
        session_id="zm-s",
    )
    assert t1.recommendations

    t2 = orch.handle_message(
        ChatRequest(message="pizza", conversation_id="zm-1", explore_mode="veg"),
        session_id="zm-s",
    )
    assert t2.recommendations == []
    pizza_call = spy.calls[-1]
    assert pizza_call["verified_dishes"] == []
    assert pizza_call["history"] == []
    assert pizza_call["has_last_recs"] is False
    lowered = t2.assistant_message.lower()
    assert "medu vada" not in lowered
    assert "idli sambar" not in lowered
    assert "sweet corner" not in lowered
    assert "couldn't find" in lowered or "pizza" in lowered
