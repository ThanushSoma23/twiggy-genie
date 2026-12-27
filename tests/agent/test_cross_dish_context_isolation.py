"""Regression tests ensuring Genie AI isolates context across unrelated dish switches.

Verifies:
- New dish/category requests clear stale dish query, search-scoped budget, spice bounds,
  mood, cuisine, rejected dish IDs/keywords, shortlist, and selection state.
- Follow-up refinements ("Something cheaper", "Show another") preserve the active dish.
- Explicit conversation-wide budgets persist across searches while search-specific budgets do not.
- Global dietary/profile preferences, allergen exclusions, and 10 km location filters
  survive every topic switch.
- Semantic AI `turn_type` / `clear_previous_intent` / `active_dish_query` updates isolate
  new dish searches even if an LLM echoes stale `max_price` or spice args.
"""

from __future__ import annotations

import os
import re
from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import (
    AgentPlan,
    ExtractedPlanConstraints,
    LLMProvider,
    OpenAIProvider,
    PlannedToolCall,
)
from app.agent.state import InMemoryConversationStore
from app.core.config import get_settings
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.schemas.chat import ChatRequest
from app.schemas.common import DietType
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orch(
    session: Session,
    *,
    provider: LLMProvider | None = None,
    session_key: str = "xdish-sess",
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


class _ScriptedProvider(LLMProvider):
    provider_name = "scripted_xdish"

    def __init__(self, plans: list[AgentPlan]) -> None:
        self._plans = list(plans)
        self.seen_snapshots: list[dict[str, Any]] = []
        self.seen_histories: list[list[dict[str, str]]] = []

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
        self.seen_snapshots.append(dict(constraints_snapshot))
        self.seen_histories.append(list(history))
        return self._plans.pop(0)


def test_biryani_under_300_to_paneer_butter_masala_to_gulab_jamun(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Exact 3-turn reported flow clears budget/context cleanly on each new dish."""
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Biryani under ₹300.",
            city="Hyderabad",
            conversation_id="flow-b-p-g",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 300
    assert t1.active_constraints["budget_scope"] == "search"
    assert t1.active_constraints["last_search_query"] == "biryani"
    assert t1.recommendations
    assert all("biryani" in d.name.lower() for d in t1.recommendations)
    assert all(int(d.price) <= 300 for d in t1.recommendations)

    # Switch to Bengaluru for Paneer Butter Masala (Bengaluru has PBM & Gulab Jamun in 10 km).
    t2 = orch.handle_message(
        ChatRequest(
            message="Show Paneer Butter Masala in Bengaluru.",
            city="Bengaluru",
            conversation_id="flow-b-p-g",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["budget_scope"] is None
    assert t2.active_constraints["last_search_query"] == "paneer butter masala"
    assert t2.active_constraints["city"] == "Bengaluru"
    assert t2.recommendations
    assert all("paneer butter masala" in d.name.lower() for d in t2.recommendations)
    assert all("biryani" not in d.name.lower() for d in t2.recommendations)

    t3 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            conversation_id="flow-b-p-g",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t3.active_constraints["budget"] is None
    assert t3.active_constraints["last_search_query"] == "gulab jamun"
    assert t3.active_constraints["city"] == "Bengaluru"
    assert t3.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t3.recommendations)
    assert all("paneer" not in d.name.lower() for d in t3.recommendations)
    assert all("biryani" not in d.name.lower() for d in t3.recommendations)


def test_biryani_under_300_to_gulab_jamun_directly(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Switching straight from a ₹120-capped Biryani search to Gulab Jamun finds real items."""
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Biryani under ₹120.",
            city="Mumbai",
            conversation_id="flow-b-g",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 120
    assert t1.active_constraints["last_search_query"] == "biryani"

    t2 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun in Bengaluru.",
            city="Bengaluru",
            conversation_id="flow-b-g",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["last_search_query"] == "gulab jamun"
    assert t2.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t2.recommendations)


def test_paneer_with_budget_to_biryani_clears_paneer_budget(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Show me spicy paneer under ₹200.",
            city="Bengaluru",
            conversation_id="flow-p-b",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 200
    assert t1.active_constraints["min_spice_level"] == 3
    assert t1.active_constraints["last_search_query"] == "paneer"

    t2 = orch.handle_message(
        ChatRequest(
            message="Find Biryani in Hyderabad.",
            city="Hyderabad",
            conversation_id="flow-p-b",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["min_spice_level"] is None
    assert t2.active_constraints["max_spice_level"] is None
    assert t2.active_constraints["last_search_query"] == "biryani"
    assert t2.active_constraints["city"] == "Hyderabad"
    assert t2.recommendations
    assert all("biryani" in d.name.lower() for d in t2.recommendations)
    assert all(d.restaurant_id != "" for d in t2.recommendations)
    assert t2.active_constraints["last_search_query"] == "biryani"
    assert {d.id for d in t2.recommendations}.isdisjoint({d.id for d in t1.recommendations})


def test_chicken_to_vegetarian_dessert_switches_cleanly(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Show spicy chicken under ₹250.",
            city="Bengaluru",
            conversation_id="flow-c-vd",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 250
    assert t1.active_constraints["min_spice_level"] == 3

    t2 = orch.handle_message(
        ChatRequest(
            message="Actually I want a vegetarian dessert.",
            city="Bengaluru",
            conversation_id="flow-c-vd",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["min_spice_level"] is None
    assert t2.active_constraints["last_search_query"] is None
    assert t2.active_constraints["last_requested_category"] == "desserts"
    assert t2.active_constraints["diet_type"] == "veg"
    assert t2.recommendations
    assert all(d.veg_type.value == "veg" for d in t2.recommendations)
    assert all("chicken" not in d.name.lower() for d in t2.recommendations)


def test_new_dish_after_zero_result_search_succeeds(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find pizza under ₹200.",
            city="Bengaluru",
            conversation_id="flow-zero-gj",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t1.recommendations == []
    assert t1.active_constraints["budget"] == 200

    t2 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            conversation_id="flow-zero-gj",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["last_search_query"] == "gulab jamun"
    assert t2.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t2.recommendations)


def test_new_dish_after_rejecting_recommendations_clears_rejections(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Biryani under ₹300.",
            city="Hyderabad",
            conversation_id="flow-rej-gj",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.recommendations

    t2 = orch.handle_message(
        ChatRequest(
            message="I don't like these options. Show me something different.",
            city="Hyderabad",
            conversation_id="flow-rej-gj",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["rejected_dish_count"] > 0

    t3 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun in Bengaluru.",
            city="Bengaluru",
            conversation_id="flow-rej-gj",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t3.active_constraints["rejected_dish_count"] == 0
    assert t3.active_constraints["rejected_keywords"] == []
    assert t3.active_constraints["budget"] is None
    assert t3.active_constraints["last_search_query"] == "gulab jamun"
    assert t3.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t3.recommendations)


def test_refinements_something_cheaper_and_show_another_preserve_context(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    active_dish_query="Butter Chicken",
                    budget=450,
                    budget_scope="search",
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "max_price": 450, "limit": 5},
                    )
                ],
            ),
            AgentPlan(
                turn_type="refinement",
                intent="cheaper",
                extracted_constraints=ExtractedPlanConstraints(price_adjustment="cheaper"),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "sort_by": "price_asc", "limit": 5},
                    )
                ],
            ),
            AgentPlan(
                turn_type="rejection",
                intent="different",
                extracted_constraints=ExtractedPlanConstraints(reject_previous=True),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "limit": 5},
                    )
                ],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Butter Chicken under ₹450.",
            city="Bengaluru",
            conversation_id="flow-ref",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.recommendations
    assert all("butter chicken" in d.name.lower() for d in t1.recommendations)
    assert all(int(d.price) <= 450 for d in t1.recommendations)

    # "Something cheaper" keeps Butter Chicken and tightens budget below previous cap.
    t2 = orch.handle_message(
        ChatRequest(
            message="Something cheaper.",
            city="Bengaluru",
            conversation_id="flow-ref",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["last_search_query"] == "butter chicken"
    assert t2.active_constraints["budget"] is not None
    assert t2.active_constraints["budget"] < 450
    for dish in t2.recommendations:
        assert "butter chicken" in dish.name.lower()
        assert int(dish.price) <= t2.active_constraints["budget"]

    # "Show another" keeps Butter Chicken intent while rejecting prior options.
    t3 = orch.handle_message(
        ChatRequest(
            message="Show another Butter Chicken.",
            city="Bengaluru",
            conversation_id="flow-ref",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t3.active_constraints["last_search_query"] == "butter chicken"
    assert t3.active_constraints["budget"] == t2.active_constraints["budget"]


def test_allergies_strict_veg_and_10km_location_survive_every_switch(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    # Strict saved vegetarian profile + peanut allergy + Bengaluru GPS coordinates.
    blr_lat, blr_lng = 12.9716, 77.5946
    orch = _orch(
        sqlite_session,
        provider=None,
        profile_diet_type=DietType.VEG,
        profile_excluded_allergens=["peanut"],
    )

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Paneer Butter Masala under ₹250.",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="flow-global",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["diet_type"] == "veg"
    assert "peanut" in t1.active_constraints["excluded_allergens"]
    assert t1.active_constraints["delivery_lat"] == blr_lat
    assert t1.active_constraints["delivery_lng"] == blr_lng
    assert t1.active_constraints["budget"] == 250

    t2 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="flow-global",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    # Temporary budget cleared, while global safety & 10 km location survived!
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["diet_type"] == "veg"
    assert t2.active_constraints["profile_diet_type"] == "veg"
    assert "peanut" in t2.active_constraints["excluded_allergens"]
    assert t2.active_constraints["city"] == "Bengaluru"
    assert t2.active_constraints["delivery_lat"] == blr_lat
    assert t2.active_constraints["delivery_lng"] == blr_lng
    assert t2.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t2.recommendations)
    assert all(d.veg_type.value == "veg" for d in t2.recommendations)
    assert all("peanut" not in [a.lower() for a in d.allergens] for d in t2.recommendations)
    assert all(d.distance_km is not None and d.distance_km <= 10.0 for d in t2.recommendations)


def test_explicit_conversation_budget_survives_topic_switch(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Only an explicitly conversation-wide budget persists across unrelated dishes."""
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Keep all searches under ₹300 and find Paneer Butter Masala.",
            city="Bengaluru",
            conversation_id="flow-conv-budget",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 300
    assert t1.active_constraints["conversation_budget"] == 300
    assert t1.active_constraints["budget_scope"] == "conversation"

    t2 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            conversation_id="flow-conv-budget",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["last_search_query"] == "gulab jamun"
    assert t2.active_constraints["conversation_budget"] == 300
    assert t2.active_constraints["budget"] == 300
    assert t2.active_constraints["budget_scope"] == "conversation"
    assert t2.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t2.recommendations)
    assert all(int(d.price) <= 300 for d in t2.recommendations)


def test_semantic_ai_new_request_strips_echoed_stale_budget_from_tool_call(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """If OpenAI flags a new food intent, any stale echoed max_price is stripped."""
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    active_dish_query="Biryani",
                    budget=120,
                    budget_scope="search",
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Biryani", "max_price": 120, "limit": 5},
                    )
                ],
            ),
            # Simulate LLM semantically switching to Gulab Jamun while echoing stale max_price=120.
            AgentPlan(
                turn_type="new_request",
                intent="search",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    active_dish_query="Gulab Jamun",
                    budget=120,
                    budget_scope="search",
                    topic_switch=True,
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Gulab Jamun", "max_price": 120, "limit": 5},
                    )
                ],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    t1 = orch.handle_message(
        ChatRequest(
            message="Find Biryani under ₹120.",
            city="Hyderabad",
            conversation_id="flow-stale-echo",
            explore_mode="nonveg",
        ),
        session_id="xdish-sess",
    )
    assert t1.active_constraints["budget"] == 120

    t2 = orch.handle_message(
        ChatRequest(
            message="Actually let's look at Gulab Jamun.",
            city="Bengaluru",
            conversation_id="flow-stale-echo",
            explore_mode="veg",
        ),
        session_id="xdish-sess",
    )
    assert t2.active_constraints["budget"] is None
    assert t2.active_constraints["last_search_query"] == "gulab jamun"
    assert t2.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t2.recommendations)


@pytest.mark.integration
def test_live_openai_cross_dish_context_isolation_flow(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Real OpenAI verification: Biryani ₹300 -> Paneer Butter Masala -> Gulab Jamun -> cheaper."""
    settings = get_settings()
    if not (os.environ.get("OPENAI_API_KEY") or settings.openai_api_key):
        pytest.skip("OPENAI_API_KEY not configured.")
    provider = OpenAIProvider()
    if not provider.is_available():
        pytest.skip("OpenAI provider unavailable (placeholder key).")

    _seed(sqlite_session, dataset_dir)
    orch = _orch(
        sqlite_session,
        provider=provider,
        session_key="live-xdish-sess",
        profile_excluded_allergens=["peanut"],
    )

    # 1. Biryani under ₹120 (tight budget that would exclude real Gulab Jamun if leaked!)
    t1 = orch.handle_message(
        ChatRequest(
            message="Find Biryani under ₹300.",
            city="Hyderabad",
            conversation_id="live-xdish-1",
            explore_mode="nonveg",
        ),
        session_id="live-xdish-sess",
    )
    if t1.mode != "agent" and any("unavailable" in n.lower() for n in t1.safety_notes):
        pytest.skip("OpenAI API unavailable during live test.")
    assert t1.mode == "agent" and t1.agent_ready is True
    assert t1.active_constraints["budget"] == 300
    assert t1.recommendations
    assert all("biryani" in d.name.lower() for d in t1.recommendations)
    assert all(int(d.price) <= 300 for d in t1.recommendations)
    assert not re.search(r"\bR\d{3,}\b", t1.assistant_message)

    # 2. Switch to Paneer Butter Masala in Bengaluru -> clears ₹300 Biryani budget.
    t2 = orch.handle_message(
        ChatRequest(
            message="Show Paneer Butter Masala.",
            city="Bengaluru",
            conversation_id="live-xdish-1",
            explore_mode="nonveg",
        ),
        session_id="live-xdish-sess",
    )
    assert t2.mode == "agent"
    assert t2.active_constraints["budget"] is None
    assert "peanut" in t2.active_constraints["excluded_allergens"]
    assert t2.recommendations
    assert all("paneer butter masala" in d.name.lower() for d in t2.recommendations)
    assert all("biryani" not in d.name.lower() for d in t2.recommendations)

    # 3. Switch to Gulab Jamun -> returns real Gulab Jamun cards matching prose.
    t3 = orch.handle_message(
        ChatRequest(
            message="Find Gulab Jamun.",
            city="Bengaluru",
            conversation_id="live-xdish-1",
            explore_mode="veg",
        ),
        session_id="live-xdish-sess",
    )
    assert t3.mode == "agent"
    assert t3.active_constraints["budget"] is None
    assert "peanut" in t3.active_constraints["excluded_allergens"]
    assert t3.recommendations
    assert all("gulab jamun" in d.name.lower() for d in t3.recommendations)
    assert "gulab jamun" in t3.assistant_message.lower()
    assert not re.search(r"\bR\d{3,}\b", t3.assistant_message)

    # 4. Follow-up refinement -> "Something cheaper" preserves Gulab Jamun.
    t4 = orch.handle_message(
        ChatRequest(
            message="Something cheaper.",
            city="Bengaluru",
            conversation_id="live-xdish-1",
            explore_mode="veg",
        ),
        session_id="live-xdish-sess",
    )
    assert t4.mode == "agent"
    assert t4.active_constraints["last_search_query"] == "gulab jamun"
    assert t4.active_constraints["budget"] is not None
    for d in t4.recommendations:
        assert "gulab jamun" in d.name.lower()
        assert int(d.price) <= t4.active_constraints["budget"]
