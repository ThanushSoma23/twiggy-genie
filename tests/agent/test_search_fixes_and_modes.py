"""Regression tests for sort_by coercion, Chilli Paneer/Biryani search, and auto switching."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import AgentPlan, AgentProviderError, LLMProvider, PlannedToolCall
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.mcp.schemas import GetMenuInput, SearchDishesInput
from app.schemas.chat import ChatRequest
from app.schemas.common import DietType
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


class _MalformedArgsProvider(LLMProvider):
    provider_name = "malformed_mock"

    def __init__(self, tool_calls: list[PlannedToolCall], *, fail: bool = False) -> None:
        self._tool_calls = tool_calls
        self._fail = fail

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
        if self._fail:
            raise AgentProviderError("Simulated OpenAI outage")
        return AgentPlan(intent="search", tool_calls=list(self._tool_calls))


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orch(
    session: Session,
    *,
    provider: LLMProvider | None = None,
    profile_diet_type: DietType | None = None,
    profile_excluded_allergens: list[str] | None = None,
) -> TwiggyAgentOrchestrator:
    ctx = ToolExecutionContext(
        session_key="search-fix-sess",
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


def test_sort_by_schema_normalizes_null_invalid_and_aliases() -> None:
    assert SearchDishesInput(sort_by=None).sort_by == "rating"  # type: ignore[arg-type]
    assert SearchDishesInput(sort_by=123).sort_by == "rating"  # type: ignore[arg-type]
    assert SearchDishesInput(sort_by="cheapest").sort_by == "price_asc"
    assert SearchDishesInput(sort_by="highest_price").sort_by == "price_desc"
    assert SearchDishesInput(sort_by="fastest").sort_by == "prep_time"
    assert SearchDishesInput(sort_by="unknown_value").sort_by == "rating"
    assert SearchDishesInput(excluded_allergens=None).excluded_allergens == []  # type: ignore[arg-type]

    assert GetMenuInput(restaurant_id="R001", sort_by=None).sort_by == "id"  # type: ignore[arg-type]
    assert GetMenuInput(restaurant_id="R001", sort_by="popular").sort_by == "rating"


def test_llm_malformed_sort_by_null_still_returns_real_chilli_paneer(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _MalformedArgsProvider(
        [
            PlannedToolCall(
                name="search_dishes",
                arguments={
                    "query": "Chilli Paneer",
                    "city": "Bengaluru",
                    "sort_by": None,
                    "excluded_allergens": None,
                    "limit": 5,
                },
            )
        ]
    )
    orch = _orch(sqlite_session, provider=provider)
    res = orch.handle_message(
        ChatRequest(
            message="Show me Chilli Paneer",
            city="Bengaluru",
            conversation_id="cp-blr",
            explore_mode="nonveg",
        ),
        session_id="search-fix-sess",
    )
    assert res.mode == "agent"
    assert res.explore_mode == "veg"
    assert res.recommendations
    assert all("chilli paneer" in d.name.lower() for d in res.recommendations)
    assert all(d.veg_type.value == "veg" for d in res.recommendations)
    assert not any("sort_by" in note for note in res.safety_notes)


def test_chilli_paneer_under_250_truthful_zero_and_fallback_recovery(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    # Deterministic fallback when OpenAI fails
    orch = _orch(
        sqlite_session,
        provider=_MalformedArgsProvider([], fail=True),
        profile_excluded_allergens=["peanut"],
    )
    res = orch.handle_message(
        ChatRequest(
            message="Show me Chilli Paneer under 250",
            city="Bengaluru",
            conversation_id="cp-250",
            explore_mode="nonveg",
        ),
        session_id="search-fix-sess",
    )
    assert res.mode == "deterministic_fallback"
    assert res.explore_mode == "veg"
    assert "peanut" in res.active_constraints["excluded_allergens"]
    # Open Chilli Paneer in Bengaluru starts at INR 272 -> truthfully 0 matches <= 250.
    assert res.recommendations == []
    assert "chilli paneer" in res.assistant_message.lower()


def test_biryani_ambiguity_and_location_availability(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None)

    # Bengaluru has 0 biryani rows -> honest nearby unavailability message.
    blr = orch.handle_message(
        ChatRequest(
            message="Show me Biryani",
            city="Bengaluru",
            conversation_id="bir-blr",
            explore_mode="veg",
        ),
        session_id="search-fix-sess",
    )
    assert blr.explore_mode == "veg"
    assert blr.recommendations == []
    assert "near your current delivery location" in blr.assistant_message.lower()

    # Hyderabad has BOTH veg and nonveg biryani -> generic "Biryani" respects current mode!
    hyd_veg = orch.handle_message(
        ChatRequest(
            message="Show me Biryani",
            city="Hyderabad",
            conversation_id="bir-hyd-veg",
            explore_mode="veg",
        ),
        session_id="search-fix-sess",
    )
    assert hyd_veg.explore_mode == "veg"
    assert hyd_veg.recommendations
    assert all("biryani" in d.name.lower() for d in hyd_veg.recommendations)
    assert all(d.veg_type.value == "veg" for d in hyd_veg.recommendations)

    hyd_nv = orch.handle_message(
        ChatRequest(
            message="Show me Biryani",
            city="Hyderabad",
            conversation_id="bir-hyd-nv",
            explore_mode="nonveg",
        ),
        session_id="search-fix-sess",
    )
    assert hyd_nv.explore_mode == "nonveg"
    assert hyd_nv.recommendations
    assert all("biryani" in d.name.lower() for d in hyd_nv.recommendations)

    # Explicit Chicken Biryani in Veg mode auto-switches to Non-Veg in Hyderabad.
    cb = orch.handle_message(
        ChatRequest(
            message="Show me Chicken Biryani",
            city="Hyderabad",
            conversation_id="cb-hyd",
            explore_mode="veg",
        ),
        session_id="search-fix-sess",
    )
    assert cb.explore_mode == "nonveg"
    assert cb.recommendations
    assert all("chicken biryani" in d.name.lower() for d in cb.recommendations)


def test_saved_veg_profile_blocks_silent_nonveg_auto_switch(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=None, profile_diet_type=DietType.VEG)
    res = orch.handle_message(
        ChatRequest(
            message="Show me Chicken Biryani",
            city="Hyderabad",
            conversation_id="saved-veg-cb",
            explore_mode="veg",
        ),
        session_id="search-fix-sess",
    )
    assert res.explore_mode == "veg"
    assert res.pending_mode_switch is not None
    assert res.pending_mode_switch["requires_profile_confirm"] is True
    assert res.recommendations == []
