"""Regression tests for strict categories, mood switching, and follow-up modifiers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import _CATEGORY_KEYWORDS, _MOOD_DISH_KEYWORDS, TwiggyAgentOrchestrator
from app.agent.provider import AgentPlan, LLMProvider, PlannedToolCall
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.schemas.chat import ChatRequest
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

_SWEET_KEYWORDS = _CATEGORY_KEYWORDS["sweets"]
_ROMANTIC_KEYWORDS = _MOOD_DISH_KEYWORDS["romantic"]


class _MisbehavingCategoryProvider(LLMProvider):
    """Simulates an LLM that returns wrong staple queries (dosa/idli/khichdi) or stale dishes."""

    provider_name = "misbehaving_mock"

    def __init__(self, tool_calls: list[PlannedToolCall] | None = None) -> None:
        self._tool_calls = tool_calls or []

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
        return AgentPlan(intent="search", tool_calls=list(self._tool_calls))


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orch(
    session: Session,
    *,
    provider: LLMProvider | None = None,
    session_key: str = "intent-fix-sess",
) -> TwiggyAgentOrchestrator:
    ctx = ToolExecutionContext(session_key=session_key, _bound_session=session)
    return TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=provider,
        store=InMemoryConversationStore(),
    )


def _is_sweet(name: str) -> bool:
    lowered = name.lower()
    return any(kw in lowered for kw in _SWEET_KEYWORDS)


def _is_romantic(name: str) -> bool:
    lowered = name.lower()
    return any(kw in lowered for kw in _ROMANTIC_KEYWORDS)


def test_paneer_biryani_then_sweets_returns_only_sweets_even_if_llm_returns_dosa(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    # Even if LLM mistakenly calls search_dishes for dosa/idli/khichdi, strict category wins.
    provider = _MisbehavingCategoryProvider(
        [
            PlannedToolCall(
                name="search_dishes",
                arguments={"query": "dosa", "city": "Bengaluru", "limit": 5},
            )
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    t1 = orch.handle_message(
        ChatRequest(
            message="Paneer Biryani",
            city="Hyderabad",
            conversation_id="pb-sweets",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t1.recommendations
    assert all("biryani" in d.name.lower() for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="sweets",
            city="Hyderabad",
            conversation_id="pb-sweets",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    # Hyderabad has 0 sweets in the dataset -> honest zero results (never dosa/idli/khichdi!).
    assert t2.active_constraints["last_requested_category"] == "sweets"
    assert t2.active_constraints["last_search_query"] is None
    assert t2.recommendations == []
    assert not any(
        bad in t2.assistant_message.lower() for bad in ("dosa", "idli", "khichdi", "biryani")
    )

    # In Bengaluru (which has real sweets within 10 km), even a misbehaving LLM returning "dosa"
    # MUST still yield ONLY real sweets/desserts.
    t3 = orch.handle_message(
        ChatRequest(
            message="sweets in Bengaluru",
            city="Bengaluru",
            conversation_id="pb-sweets",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t3.active_constraints["last_requested_category"] == "sweets"
    assert t3.active_constraints["last_search_query"] is None
    assert t3.recommendations
    for dish in t3.recommendations:
        lowered = dish.name.lower()
        assert _is_sweet(dish.name), f"Unexpected non-sweet dish: {dish.name}"
        assert not any(bad in lowered for bad in ("dosa", "idli", "khichdi", "biryani"))


def test_paneer_biryani_then_romantic_returns_fresh_date_night_dishes(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    # Simulate an LLM repeating the previous Paneer Biryani query on "romantic".
    provider = _MisbehavingCategoryProvider(
        [
            PlannedToolCall(
                name="search_dishes",
                arguments={"query": "paneer biryani", "city": "Hyderabad", "limit": 5},
            )
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    t1 = orch.handle_message(
        ChatRequest(
            message="Paneer Biryani",
            city="Hyderabad",
            conversation_id="pb-romantic",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t1.recommendations
    prior_ids = {d.id for d in t1.recommendations}

    t2 = orch.handle_message(
        ChatRequest(
            message="romantic",
            city="Hyderabad",
            conversation_id="pb-romantic",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t2.active_constraints["food_mood"] == "romantic"
    assert t2.active_constraints["last_search_query"] is None
    assert t2.active_constraints["last_requested_category"] is None
    assert t2.recommendations
    assert {d.id for d in t2.recommendations}.isdisjoint(prior_ids)
    assert all(_is_romantic(d.name) for d in t2.recommendations)
    assert all("biryani" not in d.name.lower() for d in t2.recommendations)


def test_butter_chicken_then_desserts_excludes_butter_chicken(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="Butter Chicken",
            city="Bengaluru",
            conversation_id="bc-desserts",
            explore_mode="nonveg",
        ),
        session_id="intent-fix-sess",
    )
    assert t1.recommendations
    assert all("butter chicken" in d.name.lower() for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="desserts",
            city="Bengaluru",
            conversation_id="bc-desserts",
            explore_mode="nonveg",
        ),
        session_id="intent-fix-sess",
    )
    assert t2.active_constraints["last_requested_category"] == "desserts"
    assert t2.active_constraints["last_search_query"] is None
    assert t2.recommendations
    assert all(_is_sweet(d.name) for d in t2.recommendations)
    assert all("butter chicken" not in d.name.lower() for d in t2.recommendations)


def test_sweets_then_under_250_preserves_sweets_intent(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="sweets",
            city="Bengaluru",
            conversation_id="sweets-budget",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t1.recommendations
    assert all(_is_sweet(d.name) for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="under 250",
            city="Bengaluru",
            conversation_id="sweets-budget",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert t2.active_constraints["last_requested_category"] == "sweets"
    assert t2.active_constraints["budget"] == 250
    for dish in t2.recommendations:
        assert _is_sweet(dish.name), f"Non-sweet leaked after 'under 250': {dish.name}"
        assert dish.price <= 250


def test_romantic_then_make_it_spicy_preserves_romantic_mood_and_spice(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    t1 = orch.handle_message(
        ChatRequest(
            message="romantic",
            city="Bengaluru",
            conversation_id="rom-spicy",
            explore_mode="nonveg",
        ),
        session_id="intent-fix-sess",
    )
    assert t1.active_constraints["food_mood"] == "romantic"
    assert t1.recommendations
    assert all(_is_romantic(d.name) for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="make it spicy",
            city="Bengaluru",
            conversation_id="rom-spicy",
            explore_mode="nonveg",
        ),
        session_id="intent-fix-sess",
    )
    assert t2.active_constraints["food_mood"] == "romantic"
    assert t2.active_constraints["min_spice_level"] == 3
    for dish in t2.recommendations:
        assert _is_romantic(dish.name), f"Non-romantic dish after 'make it spicy': {dish.name}"
        assert dish.spice_level >= 3


def test_zero_matching_desserts_returns_honest_empty_without_staples(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _MisbehavingCategoryProvider([])
    orch = _orch(sqlite_session, provider=provider)

    res = orch.handle_message(
        ChatRequest(
            message="desserts under 50",
            city="Bengaluru",
            conversation_id="zero-desserts",
            explore_mode="veg",
        ),
        session_id="intent-fix-sess",
    )
    assert res.active_constraints["last_requested_category"] == "desserts"
    assert res.recommendations == []
    msg = res.assistant_message.lower()
    assert "couldn't find" in msg or "could not find" in msg or "no " in msg
    assert not any(bad in msg for bad in ("dosa", "idli", "khichdi"))
