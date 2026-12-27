"""Tests for Genie AI Veg/Non-Veg exploration modes, mood intelligence, and mixed cart safety."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import (
    AgentPlan,
    AgentProviderError,
    LLMProvider,
    sanitize_internal_ids,
)
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.dish import Dish
from app.models.user import User
from app.schemas.chat import ChatRequest
from app.schemas.common import DietType
from app.services.cart_service import CartService
from app.services.order_service import OrderService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


class _FailingProvider(LLMProvider):
    provider_name = "failing_mock"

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
        raise AgentProviderError("Simulated LLM outage")


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orchestrator(
    session: Session,
    *,
    provider: LLMProvider | None = None,
    store: InMemoryConversationStore | None = None,
    session_key: str = "mode-sess-1",
    user_id: str | None = None,
    profile_diet_type: DietType | str | None = None,
    profile_excluded_allergens: list[str] | None = None,
) -> TwiggyAgentOrchestrator:
    ctx = ToolExecutionContext(
        session_key=session_key,
        user_id=user_id,
        default_diet_type=profile_diet_type if isinstance(profile_diet_type, DietType) else None,
        default_excluded_allergens=list(profile_excluded_allergens or []),
        _bound_session=session,
    )
    executor = TwiggyMCPExecutor(ctx)
    return TwiggyAgentOrchestrator(
        executor=executor,
        provider=provider,
        store=store or InMemoryConversationStore(),
        profile_diet_type=profile_diet_type,
        profile_excluded_allergens=profile_excluded_allergens,
    )


def test_veg_mode_chicken_biryani_prompts_and_yes_switches_and_replays(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    turn1 = orch.handle_message(
        ChatRequest(
            message="I want chicken biryani in Hyderabad",
            conversation_id="conv-veg-nonveg",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn1.explore_mode == "veg"
    assert turn1.pending_mode_switch is not None
    assert turn1.pending_mode_switch["target_mode"] == "nonveg"
    assert turn1.recommendations == []
    assert "chicken biryani" in turn1.assistant_message.lower()
    assert "non-vegetarian" in turn1.assistant_message.lower()
    assert "switch to non-veg" in turn1.assistant_message.lower()

    # Frontend still sends stale explore_mode="veg" on the YES turn before flipping UI toggle.
    turn2 = orch.handle_message(
        ChatRequest(
            message="Yes",
            conversation_id="conv-veg-nonveg",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn2.explore_mode == "nonveg"
    assert turn2.pending_mode_switch is None
    assert turn2.recommendations
    assert any(
        "chicken" in d.name.lower() or "biryani" in d.name.lower()
        for d in turn2.recommendations
    )


def test_veg_mode_conflict_decline_and_not_now_stay_veg(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    turn1 = orch.handle_message(
        ChatRequest(
            message="I want chicken biryani",
            conversation_id="conv-decline",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn1.pending_mode_switch is not None

    turn2 = orch.handle_message(
        ChatRequest(
            message="Not now",
            conversation_id="conv-decline",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn2.explore_mode == "veg"
    assert turn2.pending_mode_switch is None
    assert turn2.recommendations == []
    assert "vegetarian" in turn2.assistant_message.lower()


def test_veg_mode_vegetarian_biryani_no_switch_prompt(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orchestrator(sqlite_session)

    res = orch.handle_message(
        ChatRequest(
            message="I want vegetarian biryani in Hyderabad",
            conversation_id="conv-veg-biryani",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert res.explore_mode == "veg"
    assert res.pending_mode_switch is None
    assert all(d.veg_type.value == "veg" for d in res.recommendations)


def test_nonveg_mode_paneer_dish_prompts_switch_to_veg(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    turn1 = orch.handle_message(
        ChatRequest(
            message="Show me paneer butter masala",
            conversation_id="conv-nv-veg",
            explore_mode="nonveg",
        ),
        session_id="mode-sess-1",
    )
    assert turn1.explore_mode == "nonveg"
    assert turn1.pending_mode_switch is not None
    assert turn1.pending_mode_switch["target_mode"] == "veg"
    assert turn1.recommendations == []

    turn2 = orch.handle_message(
        ChatRequest(
            message="Yes, switch to Veg",
            conversation_id="conv-nv-veg",
            explore_mode="nonveg",
        ),
        session_id="mode-sess-1",
    )
    assert turn2.explore_mode == "veg"
    assert turn2.pending_mode_switch is None
    assert all(d.veg_type.value == "veg" for d in turn2.recommendations)


def test_explicit_mode_switch_respects_saved_profile_diet(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    # Without saved strict veg profile -> immediate switch
    free_orch = _orchestrator(sqlite_session, session_key="free-sess")
    free_res = free_orch.handle_message(
        ChatRequest(
            message="Switch to Non-Veg",
            conversation_id="conv-free",
            explore_mode="veg",
        ),
        session_id="free-sess",
    )
    assert free_res.explore_mode == "nonveg"
    assert free_res.pending_mode_switch is None

    # Switch straight back to Veg
    back_res = free_orch.handle_message(
        ChatRequest(
            message="Switch to Veg",
            conversation_id="conv-free",
            explore_mode="nonveg",
        ),
        session_id="free-sess",
    )
    assert back_res.explore_mode == "veg"
    assert back_res.pending_mode_switch is None

    # With saved strict veg profile -> ask confirmation before overriding saved profile
    veg_orch = _orchestrator(
        sqlite_session,
        session_key="saved-veg-sess",
        profile_diet_type=DietType.VEG,
    )
    guard_res = veg_orch.handle_message(
        ChatRequest(
            message="Switch to Non-Veg",
            conversation_id="conv-saved-veg",
            explore_mode="veg",
        ),
        session_id="saved-veg-sess",
    )
    assert guard_res.explore_mode == "veg"
    assert guard_res.pending_mode_switch is not None
    assert guard_res.pending_mode_switch["requires_profile_confirm"] is True
    assert "saved" in guard_res.assistant_message.lower()


def test_stale_pending_confirmation_cleared_by_unrelated_topic_and_meant_else(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    turn1 = orch.handle_message(
        ChatRequest(
            message="I want chicken biryani",
            conversation_id="conv-stale",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn1.pending_mode_switch is not None

    # Unrelated topic clears stale pending confirmation and serves desserts in Veg mode.
    turn2 = orch.handle_message(
        ChatRequest(
            message="Forget that, show me desserts",
            conversation_id="conv-stale",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn2.pending_mode_switch is None
    assert turn2.explore_mode == "veg"
    assert all(d.veg_type.value == "veg" for d in turn2.recommendations)

    # "I meant something else" also cleanly cancels pending confirmation.
    turn3 = orch.handle_message(
        ChatRequest(
            message="I want chicken biryani",
            conversation_id="conv-else",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn3.pending_mode_switch is not None
    turn4 = orch.handle_message(
        ChatRequest(
            message="I meant something else",
            conversation_id="conv-else",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn4.pending_mode_switch is None
    assert turn4.explore_mode == "veg"


def test_allergies_and_unrelated_preferences_survive_mode_switch(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(
        sqlite_session,
        store=store,
        profile_excluded_allergens=["peanut"],
    )

    turn1 = orch.handle_message(
        ChatRequest(
            message="I want chicken biryani under 500 in Hyderabad",
            conversation_id="conv-allergy-keep",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn1.pending_mode_switch is not None

    turn2 = orch.handle_message(
        ChatRequest(
            message="Yes, switch to Non-Veg",
            conversation_id="conv-allergy-keep",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert turn2.explore_mode == "nonveg"
    assert "peanut" in turn2.active_constraints["excluded_allergens"]
    assert turn2.active_constraints["budget"] == 500
    assert turn2.active_constraints["city"] == "Hyderabad"
    assert all(
        "peanut" not in [a.lower() for a in d.allergens]
        for d in turn2.recommendations
    )
    assert all(int(d.price) <= 500 for d in turn2.recommendations)


def test_mood_period_and_gym_guidance_safe_and_grounded(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orchestrator(sqlite_session, provider=_FailingProvider())

    # Happy / celebrating
    happy = orch.handle_message(
        ChatRequest(
            message="I'm celebrating today, suggest something special!",
            conversation_id="conv-happy",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert happy.recommendations
    assert happy.mode == "deterministic_fallback"

    # Sad / stressed
    sad = orch.handle_message(
        ChatRequest(
            message="I'm sad today, suggest something comforting",
            conversation_id="conv-sad",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert sad.recommendations
    assert "comfort" in sad.assistant_message.lower()

    # Period discomfort -> zero medical claims
    period = orch.handle_message(
        ChatRequest(
            message="I have period cramps, suggest something warm and comforting",
            conversation_id="conv-period",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert period.recommendations
    lowered = period.assistant_message.lower()
    for banned in ("cure", "treat", "heal", "relieve cramps", "reduce pain", "medicine"):
        assert banned not in lowered

    # Gym / fitness -> no fabricated protein grams
    gym = orch.handle_message(
        ChatRequest(
            message="I just hit the gym, need high protein food",
            conversation_id="conv-gym",
            explore_mode="nonveg",
        ),
        session_id="mode-sess-1",
    )
    assert gym.recommendations
    assert "g protein" not in gym.assistant_message.lower()
    assert "grams of protein" not in gym.assistant_message.lower()
    lower_gym = gym.assistant_message.lower()
    assert "nutrition" in lower_gym or "protein" in lower_gym


def test_ordinal_followup_and_cheaper_consistency(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch = _orchestrator(sqlite_session, store=store)

    first = orch.handle_message(
        ChatRequest(
            message="Suggest something in Bengaluru",
            conversation_id="conv-ord",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert len(first.recommendations) >= 2
    second_dish = first.recommendations[1]

    pick = orch.handle_message(
        ChatRequest(
            message="I want the second one",
            conversation_id="conv-ord",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert [d.id for d in pick.recommendations] == [second_dish.id]
    assert second_dish.name in pick.assistant_message

    cheaper = orch.handle_message(
        ChatRequest(
            message="Make it cheaper",
            conversation_id="conv-ord",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert cheaper.active_constraints["budget"] is not None
    budget_cap = cheaper.active_constraints["budget"]
    assert all(int(d.price) <= budget_cap for d in cheaper.recommendations)


def test_mixed_veg_and_nonveg_single_cart_persists_across_mode_switch_and_checkout(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    user = User(
        full_name="Mixed Tester",
        default_city="Bengaluru",
        default_address="12 MG Road, Bengaluru",
    )
    sqlite_session.add(user)
    sqlite_session.commit()
    sqlite_session.refresh(user)
    # Find one restaurant that has BOTH available veg and nonveg dishes.
    veg_dish = (
        sqlite_session.query(Dish)
        .filter(Dish.veg_type == "veg", Dish.is_available.is_(True))
        .first()
    )
    assert veg_dish is not None
    nonveg_dish = (
        sqlite_session.query(Dish)
        .filter(
            Dish.restaurant_id == veg_dish.restaurant_id,
            Dish.veg_type == "nonveg",
            Dish.is_available.is_(True),
        )
        .first()
    )
    assert nonveg_dish is not None

    cart_svc = CartService(sqlite_session)
    cart_svc.add_item(
        session_key=f"user:{user.id}",
        user_id=user.id,
        dish_id=veg_dish.id,
        quantity=1,
    )
    cart = cart_svc.add_item(
        session_key=f"user:{user.id}",
        user_id=user.id,
        dish_id=nonveg_dish.id,
        quantity=1,
    )
    assert len(cart.items) == 2

    # Switch exploration mode in Genie AI: cart items MUST remain completely intact.
    store = InMemoryConversationStore()
    orch = _orchestrator(
        sqlite_session,
        store=store,
        session_key=f"user:{user.id}",
        user_id=user.id,
    )
    switched = orch.handle_message(
        ChatRequest(
            message="Switch to Veg",
            conversation_id="conv-cart-keep",
            explore_mode="nonveg",
        ),
        session_id=f"user:{user.id}",
    )
    assert switched.explore_mode == "veg"
    assert switched.cart is not None
    assert {item.dish_id for item in switched.cart.cart.items} == {veg_dish.id, nonveg_dish.id}

    # Checkout preview + confirm works on the mixed Veg + Non-Veg cart.
    order_svc = OrderService(sqlite_session)
    preview = order_svc.preview_order(
        session_key=f"user:{user.id}",
        user_id=user.id,
        delivery_address="12 MG Road, Bengaluru",
    )
    assert len(preview.order.items) == 2
    confirmed_res = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-mixed-cart-001",
        user_confirmed=True,
        high_value_confirmed=preview.requires_high_value_confirmation,
        session_key=f"user:{user.id}",
        user_id=user.id,
    )
    assert confirmed_res.replayed is False
    assert confirmed_res.order.status == "confirmed"
    assert len(confirmed_res.order.items) == 2


def test_session_isolation_for_explore_modes_and_carts(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    orch_a = _orchestrator(sqlite_session, store=store, session_key="anon-a")
    orch_b = _orchestrator(sqlite_session, store=store, session_key="anon-b")

    res_a = orch_a.handle_message(
        ChatRequest(
            message="Switch to Veg",
            conversation_id="shared-conv-id",
            explore_mode="nonveg",
        ),
        session_id="anon-a",
    )
    res_b = orch_b.handle_message(
        ChatRequest(
            message="Switch to Non-Veg",
            conversation_id="shared-conv-id",
            explore_mode="veg",
        ),
        session_id="anon-b",
    )
    assert res_a.explore_mode == "veg"
    assert res_b.explore_mode == "nonveg"


class _SpySynthProvider(LLMProvider):
    provider_name = "spy_synth"

    def __init__(self, reply_text: str) -> None:
        self.reply_text = reply_text
        self.seen_verified: list[list[dict[str, Any]]] = []
        self.seen_referenced: list[list[dict[str, Any]]] = []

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
        self.seen_verified.append(list(verified_dishes))
        self.seen_referenced.append(list(referenced_dishes))
        return self.reply_text


def test_no_internal_restaurant_ids_in_user_facing_replies(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    import re

    _seed(sqlite_session, dataset_dir)
    # Grab two real restaurants so we can verify real name resolution + unknown ID omission.
    from app.models.restaurant import Restaurant

    restaurants = sqlite_session.query(Restaurant).order_by(Restaurant.id).all()
    rest_by_id = {r.id: r.name for r in restaurants}

    # First run with placeholder reply referencing two IDs that WILL be resolved from the actual
    # recommendations, plus two unknown IDs that MUST be cleanly omitted.
    class _DynamicSpyProvider(_SpySynthProvider):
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
            self.seen_verified.append(list(verified_dishes))
            self.seen_referenced.append(list(referenced_dishes))
            return self.reply_text

    # Seed actual top-2 Bengaluru veg dish restaurant IDs from a quick probe.
    probe = _orchestrator(sqlite_session, provider=None).handle_message(
        ChatRequest(
            message="I'm sad today, suggest something comforting in Bengaluru",
            conversation_id="conv-probe-rid",
            explore_mode="veg",
        ),
        session_id="probe-sess",
    )
    assert len(probe.recommendations) >= 2
    r1_id = probe.recommendations[0].restaurant_id
    r2_id = probe.recommendations[1].restaurant_id

    spy = _DynamicSpyProvider(
        f"Try a cozy bowl from {r1_id}, a sweet pick at {r2_id}, "
        "or a bonus dish from R999 (R888)!"
    )
    orch = _orchestrator(sqlite_session, provider=spy)

    res = orch.handle_message(
        ChatRequest(
            message="I'm sad today, suggest something comforting in Bengaluru",
            conversation_id="conv-no-rid",
            explore_mode="veg",
        ),
        session_id="mode-sess-1",
    )
    assert res.recommendations
    # Synthesizer must receive restaurant_name and NEVER restaurant_id.
    assert spy.seen_verified
    for dish_dict in spy.seen_verified[0]:
        assert "restaurant_id" not in dish_dict
        assert "restaurant_name" in dish_dict and dish_dict["restaurant_name"]

    # User-facing prose must contain NO internal restaurant IDs at all.
    assert not re.search(r"\bR\d{3,}\b", res.assistant_message)
    assert rest_by_id[r1_id] in res.assistant_message
    assert rest_by_id[r2_id] in res.assistant_message
    assert "from R999" not in res.assistant_message
    assert "()" not in res.assistant_message

    # Direct sanitizer check for unresolvable IDs without fabrication.
    cleaned = sanitize_internal_ids(
        "Dabeli from R109, Fruit Custard at R055, and Rasmalai (R031).",
        {"R109": "Urban Junction 109"},
    )
    assert cleaned == "Dabeli from Urban Junction 109, Fruit Custard, and Rasmalai."


def test_simultaneous_preferences_nonveg_mood_and_cart_quantities_preserved(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orchestrator(sqlite_session)

    # Multiple simultaneous preference changes in a single turn.
    multi = orch.handle_message(
        ChatRequest(
            message="Spicy food under 400 in Bengaluru, no peanuts or dairy",
            conversation_id="conv-multi",
            explore_mode="nonveg",
        ),
        session_id="mode-sess-1",
    )
    assert multi.active_constraints["city"] == "Bengaluru"
    assert multi.active_constraints["budget"] == 400
    assert multi.active_constraints["min_spice_level"] >= 3
    assert {"peanut", "dairy"}.issubset(set(multi.active_constraints["excluded_allergens"]))
    assert multi.recommendations

    # Mood recommendations in Non-Veg mode.
    nv_mood = orch.handle_message(
        ChatRequest(
            message="I'm tired tonight, suggest something satisfying",
            conversation_id="conv-nv-mood",
            explore_mode="nonveg",
        ),
        session_id="mode-sess-1",
    )
    assert nv_mood.explore_mode == "nonveg"
    assert nv_mood.recommendations

    # Cart quantities remain untouched across mode switch.
    user = User(
        full_name="Qty Tester",
        default_city="Bengaluru",
        default_address="15 Indiranagar, Bengaluru",
    )
    sqlite_session.add(user)
    sqlite_session.commit()
    sqlite_session.refresh(user)
    veg_dish = (
        sqlite_session.query(Dish)
        .filter(Dish.veg_type == "veg", Dish.is_available.is_(True))
        .first()
    )
    assert veg_dish is not None
    nonveg_dish = (
        sqlite_session.query(Dish)
        .filter(
            Dish.restaurant_id == veg_dish.restaurant_id,
            Dish.veg_type == "nonveg",
            Dish.is_available.is_(True),
        )
        .first()
    )
    assert nonveg_dish is not None

    cart_svc = CartService(sqlite_session)
    cart_svc.add_item(
        session_key=f"user:{user.id}",
        user_id=user.id,
        dish_id=veg_dish.id,
        quantity=2,
    )
    cart_svc.add_item(
        session_key=f"user:{user.id}",
        user_id=user.id,
        dish_id=nonveg_dish.id,
        quantity=3,
    )
    cart_orch = _orchestrator(
        sqlite_session,
        session_key=f"user:{user.id}",
        user_id=user.id,
    )
    switched = cart_orch.handle_message(
        ChatRequest(
            message="Switch to Veg",
            conversation_id="conv-qty-keep",
            explore_mode="nonveg",
        ),
        session_id=f"user:{user.id}",
    )
    assert switched.cart is not None
    qty_by_id = {item.dish_id: item.quantity for item in switched.cart.cart.items}
    assert qty_by_id == {veg_dish.id: 2, nonveg_dish.id: 3}
