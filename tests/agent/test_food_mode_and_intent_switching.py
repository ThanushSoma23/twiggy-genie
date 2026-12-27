"""Regression tests for food-mode auto-switching, category queries, and cart preservation."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import _CATEGORY_KEYWORDS, TwiggyAgentOrchestrator
from app.agent.provider import (
    AgentPlan,
    ExtractedPlanConstraints,
    LLMProvider,
    PlannedToolCall,
)
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.dish import Dish
from app.schemas.chat import ChatRequest
from app.schemas.common import DietType
from app.services.cart_service import CartService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

_SWEET_KWS = _CATEGORY_KEYWORDS["sweets"]


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orch(
    session: Session,
    *,
    provider: LLMProvider | None = None,
    session_key: str = "fmode-sess",
    profile_diet_type: DietType | None = None,
    profile_excluded_allergens: list[str] | None = None,
) -> TwiggyAgentOrchestrator:
    ctx = ToolExecutionContext(
        session_key=session_key,
        default_diet_type=profile_diet_type,
        default_excluded_allergens=list(profile_excluded_allergens or []),
        _bound_session=session,
    )
    return TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=provider,
        store=InMemoryConversationStore(),
        profile_diet_type=profile_diet_type,
        profile_excluded_allergens=profile_excluded_allergens,
    )


class _ScriptedLLM(LLMProvider):
    provider_name = "scripted_fmode"

    def __init__(self, plans: list[AgentPlan], synth_reply: str | None = None) -> None:
        self._plans = list(plans)
        self._synth_reply = synth_reply

    def is_available(self) -> bool:
        return True

    def plan_turn(
        self,
        *,
        user_message: str,
        constraints_snapshot: dict[str, Any],
        history: list[dict[str, str]],
        max_tool_calls: int = 6,
        tool_schemas: list[dict[str, Any]] | None = None,
        catalog_overview: dict[str, list[str]] | None = None,
    ) -> AgentPlan:
        return self._plans.pop(0)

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
        return self._synth_reply


def test_nonveg_to_sweets_auto_switches_to_veg_even_if_llm_echoes_sweets_and_nonveg(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Reproduces the exact production bug: Non-Veg -> 'happy' -> 'sweets'."""
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedLLM(
        [
            AgentPlan(
                turn_type="new_request",
                intent="mood_change",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    mood="happy",
                    diet_type="nonveg",
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "limit": 5},
                    ),
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Chettinad Chicken", "limit": 5},
                    ),
                ],
            ),
            # Simulate OpenAI mistakenly setting active_dish_query="sweets" & diet_type="nonveg".
            AgentPlan(
                turn_type="topic_change",
                intent="search",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    active_dish_query="sweets",
                    diet_type="nonveg",
                    topic_switch=True,
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "sweets", "diet_type": "nonveg", "limit": 5},
                    )
                ],
            ),
        ],
        synth_reply="I couldn't find any non-veg sweets in Bengaluru right now.",
    )
    orch = _orch(sqlite_session, provider=provider, profile_excluded_allergens=["peanut"])

    t1 = orch.handle_message(
        ChatRequest(
            message="happy",
            city="Bengaluru",
            conversation_id="nv-happy-sweets",
            explore_mode="nonveg",
        ),
        session_id="fmode-sess",
    )
    assert t1.recommendations
    # Duplicate base names are suppressed for broad mood browsing!
    t1_bases = [d.name.split(" (")[0].lower() for d in t1.recommendations]
    assert len(t1_bases) == len(set(t1_bases))

    t2 = orch.handle_message(
        ChatRequest(
            message="sweets",
            city="Bengaluru",
            conversation_id="nv-happy-sweets",
            explore_mode="nonveg",
        ),
        session_id="fmode-sess",
    )
    assert t2.explore_mode == "veg"
    assert t2.active_constraints["diet_type"] == "veg"
    assert t2.active_constraints["last_search_query"] is None
    assert t2.active_constraints["last_requested_category"] == "sweets"
    assert "peanut" in t2.active_constraints["excluded_allergens"]
    assert t2.recommendations
    for dish in t2.recommendations:
        assert any(k in dish.name.lower() for k in _SWEET_KWS), dish.name
        assert dish.veg_type.value == "veg"
        assert "butter chicken" not in dish.name.lower()
        assert "chicken" not in dish.name.lower()
        assert "peanut" not in [a.lower() for a in dish.allergens]
    # Contradictory "couldn't find any non-veg sweets" synthesis is rejected!
    assert "couldn't find" not in t2.assistant_message.lower()
    assert "non-veg sweets" not in t2.assistant_message.lower()


def test_nonveg_to_gulab_jamun_returns_matching_veg_results(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None, profile_excluded_allergens=["peanut"])

    res = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            conversation_id="nv-gj",
            explore_mode="nonveg",
        ),
        session_id="fmode-sess",
    )
    assert res.explore_mode == "veg"
    assert res.recommendations
    assert all("gulab jamun" in d.name.lower() for d in res.recommendations)
    assert all(d.veg_type.value == "veg" for d in res.recommendations)
    assert all("peanut" not in [a.lower() for a in d.allergens] for d in res.recommendations)


def test_chicken_to_sweets_excludes_chicken_and_preserves_allergen_and_10km(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    blr_lat, blr_lng = 12.9716, 77.5946
    orch = _orch(sqlite_session, provider=None, profile_excluded_allergens=["peanut"])

    t1 = orch.handle_message(
        ChatRequest(
            message="Show me chicken under ₹300.",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="chk-sweets",
            explore_mode="nonveg",
        ),
        session_id="fmode-sess",
    )
    assert t1.active_constraints["budget"] == 300

    t2 = orch.handle_message(
        ChatRequest(
            message="sweets",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="chk-sweets",
            explore_mode="nonveg",
        ),
        session_id="fmode-sess",
    )
    assert t2.explore_mode == "veg"
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["last_requested_category"] == "sweets"
    assert "peanut" in t2.active_constraints["excluded_allergens"]
    assert t2.active_constraints["delivery_lat"] == blr_lat
    assert t2.active_constraints["delivery_lng"] == blr_lng
    assert t2.recommendations
    for dish in t2.recommendations:
        assert any(k in dish.name.lower() for k in _SWEET_KWS)
        assert "chicken" not in dish.name.lower()
        assert dish.veg_type.value == "veg"
        assert "peanut" not in [a.lower() for a in dish.allergens]
        assert dish.distance_km is not None and dish.distance_km <= 10.0


def test_veg_to_chicken_switches_temporary_mode_when_profile_permits(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None, profile_diet_type=None)

    res = orch.handle_message(
        ChatRequest(
            message="Show me Butter Chicken.",
            city="Bengaluru",
            conversation_id="v-chk",
            explore_mode="veg",
        ),
        session_id="fmode-sess",
    )
    assert res.explore_mode == "nonveg"
    assert res.pending_mode_switch is None
    assert res.recommendations
    assert all("butter chicken" in d.name.lower() for d in res.recommendations)


def test_strict_saved_veg_profile_requires_confirmation_for_chicken(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(
        sqlite_session,
        provider=None,
        profile_diet_type=DietType.VEG,
        profile_excluded_allergens=["peanut"],
    )

    res = orch.handle_message(
        ChatRequest(
            message="Show me Butter Chicken.",
            city="Bengaluru",
            conversation_id="strict-v-chk",
            explore_mode="veg",
        ),
        session_id="fmode-sess",
    )
    assert res.explore_mode == "veg"
    assert res.pending_mode_switch is not None
    assert res.pending_mode_switch["requires_profile_confirm"] is True
    assert res.recommendations == []
    assert "peanut" in res.active_constraints["excluded_allergens"]


def test_cart_remains_unchanged_after_exploration_mode_switches(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    session_key = "cart-keep-sess"
    butter_chicken = (
        sqlite_session.query(Dish)
        .filter(Dish.name.ilike("%butter chicken%"), Dish.is_available.is_(True))
        .first()
    )
    assert butter_chicken is not None

    cart_svc = CartService(sqlite_session)
    cart_svc.add_item(session_key, butter_chicken.id, quantity=2)

    orch = _orch(
        sqlite_session,
        provider=None,
        session_key=session_key,
        profile_excluded_allergens=["peanut"],
    )
    res = orch.handle_message(
        ChatRequest(
            message="sweets",
            city="Bengaluru",
            conversation_id="cart-switch",
            explore_mode="nonveg",
        ),
        session_id=session_key,
    )
    assert res.explore_mode == "veg"
    assert res.recommendations
    assert res.cart is not None
    assert res.cart.item_count == 2
    assert res.cart.cart.items[0].dish_id == butter_chicken.id
    assert res.cart.cart.items[0].quantity == 2
