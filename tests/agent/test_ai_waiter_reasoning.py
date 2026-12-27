"""Behavioral tests for AI-driven waiter reasoning, tool repair, pooling, and live OpenAI."""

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
from app.mcp.executor import TwiggyMCPExecutor, export_tool_schemas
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
    provider: LLMProvider | None,
    session_key: str = "ai-waiter-sess",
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


class _ScriptedAIProvider(LLMProvider):
    """Records live tool_schemas + catalog_overview and returns scripted AgentPlans."""

    provider_name = "scripted_ai"

    def __init__(
        self,
        plans: list[AgentPlan],
        *,
        repaired_call: PlannedToolCall | None = None,
        synth_reply: str | None = None,
    ) -> None:
        self._plans = list(plans)
        self._repaired_call = repaired_call
        self._synth_reply = synth_reply
        self.seen_tool_schemas: list[list[dict[str, Any]]] = []
        self.seen_catalogs: list[dict[str, list[str]]] = []
        self.seen_histories: list[list[dict[str, str]]] = []
        self.repair_attempts: list[dict[str, Any]] = []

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
        self.seen_tool_schemas.append(list(tool_schemas or []))
        self.seen_catalogs.append(dict(catalog_overview or {}))
        self.seen_histories.append(list(history))
        return self._plans.pop(0)

    def repair_tool_call(
        self,
        *,
        tool_name: str,
        invalid_arguments: dict[str, Any],
        validation_error: str,
        tool_schema: dict[str, Any] | None = None,
    ) -> PlannedToolCall | None:
        self.repair_attempts.append(
            {
                "tool_name": tool_name,
                "invalid_arguments": dict(invalid_arguments),
                "validation_error": validation_error,
            }
        )
        return self._repaired_call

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


def test_live_tool_schemas_and_catalog_overview_are_exported(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    schemas = export_tool_schemas()
    names = {s["name"] for s in schemas}
    assert "search_dishes" in names and "search_restaurants" in names
    search_schema = next(s for s in schemas if s["name"] == "search_dishes")
    props = search_schema["parameters"]["properties"]
    assert {"query", "lat", "lng", "radius_km", "sort_by", "max_price"} <= set(props.keys())

    ctx = ToolExecutionContext(session_key="cat-sess", _bound_session=sqlite_session)
    catalog = TwiggyMCPExecutor(ctx).get_catalog_overview()
    assert "Bengaluru" in catalog["cities"]
    assert "Hyderabad" in catalog["cities"]
    assert "Gulab Jamun" in catalog["dishes"]
    assert "Butter Chicken" in catalog["dishes"]
    assert "Desserts" in catalog["cuisines"]


def test_ai_multi_tool_pooling_and_turn_type_topic_change(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            # Turn 1: explicit Paneer Biryani request
            AgentPlan(
                turn_type="new_request",
                intent="search",
                clear_previous_intent=True,
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Paneer Biryani", "city": "Hyderabad", "limit": 5},
                    )
                ],
            ),
            # Turn 2: refinement -> "Something cheaper" keeps Paneer Biryani and adds budget
            AgentPlan(
                turn_type="refinement",
                intent="cheaper",
                extracted_constraints=ExtractedPlanConstraints(price_adjustment="cheaper"),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Paneer Biryani", "city": "Hyderabad", "limit": 5},
                    )
                ],
            ),
            # Turn 3: topic change -> AI dynamically picks 3 real date-night DB dishes
            AgentPlan(
                turn_type="topic_change",
                intent="mood_change",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(
                    mood="romantic", topic_switch=True
                ),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "limit": 5},
                    ),
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Dal Makhani", "limit": 5},
                    ),
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Rasmalai", "limit": 5},
                    ),
                ],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    t1 = orch.handle_message(
        ChatRequest(message="Show me Paneer Biryani.", city="Hyderabad", conversation_id="mt-ai"),
        session_id="ai-waiter-sess",
    )
    assert provider.seen_tool_schemas[0]
    assert "Bengaluru" in provider.seen_catalogs[0]["cities"]
    assert t1.recommendations
    assert all("biryani" in d.name.lower() for d in t1.recommendations)
    t1_ids = {d.id for d in t1.recommendations}

    t2 = orch.handle_message(
        ChatRequest(message="Something cheaper.", city="Hyderabad", conversation_id="mt-ai"),
        session_id="ai-waiter-sess",
    )
    assert t2.active_constraints["budget"] is not None
    assert t2.recommendations
    assert all(d.price <= t2.active_constraints["budget"] for d in t2.recommendations)

    # Switch to Bengaluru for multi-dish romantic pooling
    # (Butter Chicken, Dal Makhani, Rasmalai).
    t3 = orch.handle_message(
        ChatRequest(
            message="Actually, something romantic.",
            city="Bengaluru",
            conversation_id="mt-ai",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    assert t3.mode == "agent"
    assert t3.active_constraints["last_search_query"] is None
    assert t3.active_constraints["food_mood"] == "romantic"
    assert {d.id for d in t3.recommendations}.isdisjoint(t1_ids)
    # Multi-tool pooling combines picks across calls instead of overwriting with only Rasmalai!
    rec_names = {d.name.split(" (")[0] for d in t3.recommendations}
    assert len(rec_names) >= 2


def test_ai_ambiguous_clarification_acknowledgement_and_rejection(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            # Ambiguous context: asks one neutral, non-stereotyping clarifying question.
            AgentPlan(
                turn_type="clarification",
                intent="clarify",
                needs_clarification=True,
                assistant_message=(
                    "Happy to help plan something great for them — do they have any dietary "
                    "preferences, favorite flavors, or a budget in mind?"
                ),
                clarifying_questions=["Any dietary preferences or budget to keep in mind?"],
                tool_calls=[],
            ),
            # Initial options
            AgentPlan(
                turn_type="new_request",
                intent="search",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Dosa", "city": "Bengaluru", "limit": 5},
                    )
                ],
            ),
            # Rejection: "Not that."
            AgentPlan(
                turn_type="rejection",
                intent="reject",
                extracted_constraints=ExtractedPlanConstraints(reject_previous=True),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"city": "Bengaluru", "limit": 5},
                    )
                ],
            ),
            # Acknowledgement: "Thanks!"
            AgentPlan(
                turn_type="acknowledgement",
                intent="chitchat",
                assistant_message="Anytime! Let me know whenever you want to add something.",
                tool_calls=[],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)

    clar = orch.handle_message(
        ChatRequest(
            message="I am ordering for my girlfriend.",
            city="Bengaluru",
            conversation_id="amb-rej",
        ),
        session_id="ai-waiter-sess",
    )
    assert clar.mode == "agent"
    assert clar.recommendations == []
    assert len(clar.clarifying_questions) == 1
    assert "dietary" in clar.assistant_message.lower()

    shown = orch.handle_message(
        ChatRequest(message="Show me dosa.", city="Bengaluru", conversation_id="amb-rej"),
        session_id="ai-waiter-sess",
    )
    assert shown.recommendations
    shown_ids = {d.id for d in shown.recommendations}

    rej = orch.handle_message(
        ChatRequest(message="Not that.", city="Bengaluru", conversation_id="amb-rej"),
        session_id="ai-waiter-sess",
    )
    assert rej.recommendations
    assert {d.id for d in rej.recommendations}.isdisjoint(shown_ids)
    assert rej.active_constraints["rejected_dish_count"] >= len(shown_ids)

    ack = orch.handle_message(
        ChatRequest(message="Thanks!", city="Bengaluru", conversation_id="amb-rej"),
        session_id="ai-waiter-sess",
    )
    assert ack.recommendations == []
    assert "anytime" in ack.assistant_message.lower()


def test_ai_bounded_tool_repair_and_hallucination_sanitization(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        # Invalid: negative max_price fails Pydantic gt=0 validation!
                        arguments={"query": "Chilli Paneer", "max_price": -50, "limit": 5},
                    )
                ],
            )
        ],
        repaired_call=PlannedToolCall(
            name="search_dishes",
            arguments={"query": "Chilli Paneer", "limit": 5},
        ),
        synth_reply="Try Chilli Paneer from R067 or R999 — crisp and ready to order.",
    )
    orch = _orch(sqlite_session, provider=provider)
    res = orch.handle_message(
        ChatRequest(
            message="Chilli Paneer please.",
            city="Bengaluru",
            conversation_id="repair-conv",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    assert len(provider.repair_attempts) == 1
    assert provider.repair_attempts[0]["tool_name"] == "search_dishes"
    assert res.recommendations
    assert all("chilli paneer" in d.name.lower() for d in res.recommendations)
    assert not re.search(r"\bR\d{3,}\b", res.assistant_message)
    assert res.explore_mode == "veg"


def test_ai_dietary_refinement_something_similar_but_veg(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Biryani", "city": "Hyderabad", "limit": 5},
                    )
                ],
            ),
            AgentPlan(
                turn_type="refinement",
                intent="search",
                extracted_constraints=ExtractedPlanConstraints(diet_type="veg"),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Biryani", "diet_type": "veg", "limit": 5},
                    )
                ],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)
    orch.handle_message(
        ChatRequest(
            message="Show me Biryani.",
            city="Hyderabad",
            conversation_id="sim-veg",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    t2 = orch.handle_message(
        ChatRequest(
            message="Something similar, but vegetarian.",
            city="Hyderabad",
            conversation_id="sim-veg",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    assert t2.explore_mode == "veg"
    assert t2.active_constraints["diet_type"] == "veg"
    assert t2.recommendations
    assert all("biryani" in d.name.lower() for d in t2.recommendations)
    assert all(d.veg_type.value == "veg" for d in t2.recommendations)


@pytest.mark.integration
def test_live_openai_waiter_multi_turn_reasoning(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    """Real OpenAI gpt-4o-mini integration test (auto-skips if OPENAI_API_KEY unset)."""
    settings = get_settings()
    if not (os.environ.get("OPENAI_API_KEY") or settings.openai_api_key):
        pytest.skip("OPENAI_API_KEY not configured.")
    provider = OpenAIProvider()
    if not provider.is_available():
        pytest.skip("OpenAI provider unavailable (placeholder key).")

    _seed(sqlite_session, dataset_dir)
    orch = _orch(sqlite_session, provider=provider, session_key="live-openai-sess")

    # Turn 1: Paneer Biryani in Hyderabad
    t1 = orch.handle_message(
        ChatRequest(
            message="Show me Paneer Biryani.",
            city="Hyderabad",
            conversation_id="live-ai-1",
            explore_mode="nonveg",
        ),
        session_id="live-openai-sess",
    )
    if t1.mode != "agent" and any(
        "unavailable" in note.lower() for note in t1.safety_notes
    ):
        pytest.skip(
            "OpenAI API returned an error (e.g. invalidated key / network); "
            "live test skipped while fallback remained healthy."
        )
    assert t1.mode == "agent" and t1.agent_ready is True
    assert t1.explore_mode == "veg"
    assert t1.recommendations
    assert all("biryani" in d.name.lower() for d in t1.recommendations)
    assert not re.search(r"\bR\d{3,}\b", t1.assistant_message)
    t1_ids = {d.id for d in t1.recommendations}

    # Turn 2: "Actually, something romantic." -> fresh DB recommendations, no Paneer Biryani repeat.
    t2 = orch.handle_message(
        ChatRequest(
            message="Actually, something romantic.",
            city="Hyderabad",
            conversation_id="live-ai-1",
            explore_mode="veg",
        ),
        session_id="live-openai-sess",
    )
    assert t2.mode == "agent"
    assert t2.recommendations
    assert {d.id for d in t2.recommendations}.isdisjoint(t1_ids)
    assert not re.search(r"\bR\d{3,}\b", t2.assistant_message)

    # Turn 3: Natural situational turn -> "I am tired after work." in Bengaluru
    t3 = orch.handle_message(
        ChatRequest(
            message="I am tired after work.",
            city="Bengaluru",
            conversation_id="live-ai-2",
            explore_mode="nonveg",
        ),
        session_id="live-openai-sess",
    )
    assert t3.mode == "agent"
    assert not re.search(r"\bR\d{3,}\b", t3.assistant_message)
    # Either thoughtful clarifying question OR real grounded DB recommendations.
    assert t3.recommendations or t3.clarifying_questions or t3.assistant_message


def test_cheaper_refinement_preserves_paneer_biryani_even_if_llm_clears_intent(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                clear_previous_intent=True,
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Paneer Biryani", "city": "Hyderabad", "limit": 5},
                    )
                ],
            ),
            # Simulate LLM mistakenly setting clear_previous_intent=True and dropping query.
            AgentPlan(
                turn_type="refinement",
                intent="cheaper",
                clear_previous_intent=True,
                extracted_constraints=ExtractedPlanConstraints(price_adjustment="cheaper"),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"city": "Hyderabad", "sort_by": "price_asc", "limit": 5},
                    )
                ],
            ),
        ]
    )
    orch = _orch(sqlite_session, provider=provider)
    t1 = orch.handle_message(
        ChatRequest(
            message="Show me Paneer Biryani.",
            city="Hyderabad",
            conversation_id="pb-cheap-strict",
            explore_mode="veg",
        ),
        session_id="ai-waiter-sess",
    )
    assert t1.recommendations
    assert all("paneer biryani" in d.name.lower() for d in t1.recommendations)

    t2 = orch.handle_message(
        ChatRequest(
            message="Something cheaper.",
            city="Hyderabad",
            conversation_id="pb-cheap-strict",
            explore_mode="veg",
        ),
        session_id="ai-waiter-sess",
    )
    assert t2.active_constraints["last_search_query"] == "paneer biryani"
    assert t2.active_constraints["budget"] is not None
    # Every returned dish (if any exist under the tighter budget) MUST stay Paneer Biryani!
    for dish in t2.recommendations:
        assert "paneer biryani" in dish.name.lower(), f"Unrelated dish leaked: {dish.name}"
        assert dish.price <= t2.active_constraints["budget"]


def test_rejection_prose_blocks_contradictory_nonveg_unavailable_claim(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    provider = _ScriptedAIProvider(
        [
            AgentPlan(
                turn_type="new_request",
                intent="search",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"query": "Butter Chicken", "city": "Bengaluru", "limit": 5},
                    )
                ],
            ),
            AgentPlan(
                turn_type="rejection",
                intent="reject",
                extracted_constraints=ExtractedPlanConstraints(reject_previous=True),
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"diet_type": "veg", "city": "Bengaluru", "limit": 5},
                    )
                ],
            ),
        ],
        synth_reply=(
            "It seems we're having a bit of trouble finding non-vegetarian options in Bengaluru."
        ),
    )
    orch = _orch(sqlite_session, provider=provider)
    t1 = orch.handle_message(
        ChatRequest(
            message="Butter Chicken",
            city="Bengaluru",
            conversation_id="rej-prose",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    t1_ids = {d.id for d in t1.recommendations}

    t2 = orch.handle_message(
        ChatRequest(
            message="Not that.",
            city="Bengaluru",
            conversation_id="rej-prose",
            explore_mode="nonveg",
        ),
        session_id="ai-waiter-sess",
    )
    assert t2.recommendations
    assert all(d.veg_type.value == "veg" for d in t2.recommendations)
    assert {d.id for d in t2.recommendations}.isdisjoint(t1_ids)
    msg = t2.assistant_message.lower()
    assert "trouble finding" not in msg
    assert "non-vegetarian options" not in msg
