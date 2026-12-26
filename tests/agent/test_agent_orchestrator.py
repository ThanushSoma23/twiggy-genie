"""Tests for TwiggyAgentOrchestrator using mocked LLM providers (zero paid OpenAI calls)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import (
    AgentPlan,
    AgentProviderError,
    ExtractedPlanConstraints,
    LLMProvider,
    OpenAIProvider,
    PlannedToolCall,
)
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.dish import Dish
from app.schemas.chat import ChatRequest
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

INJECTION_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


class _MockProvider(LLMProvider):
    provider_name = "mock"

    def __init__(self, plans: list[AgentPlan | Exception]) -> None:
        self._plans = list(plans)
        self.seen_constraints: list[dict[str, Any]] = []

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
        self.seen_constraints.append(dict(constraints_snapshot))
        nxt = self._plans.pop(0)
        if isinstance(nxt, Exception):
            raise nxt
        return nxt


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _orchestrator(
    session: Session,
    *,
    provider: LLMProvider | None,
    store: InMemoryConversationStore | None = None,
    session_key: str = "agent-sess-1",
) -> TwiggyAgentOrchestrator:
    executor = TwiggyMCPExecutor(
        ToolExecutionContext(session_key=session_key, _bound_session=session)
    )
    return TwiggyAgentOrchestrator(executor=executor, provider=provider, store=store)


def test_openai_provider_treats_placeholder_key_as_unavailable() -> None:
    provider = OpenAIProvider(api_key="<YOUR_OPENAI_API_KEY>")
    assert provider.is_available() is False
    with pytest.raises(AgentProviderError):
        provider.plan_turn(user_message="hi", constraints_snapshot={}, history=[])


def test_constraint_preservation_across_turns_and_no_silent_drop(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    mock = _MockProvider(
        [
            AgentPlan(
                intent="search",
                assistant_message="Searching safe vegetarian options without peanuts.",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"city": "Bengaluru", "limit": 5},
                    )
                ],
            ),
            # Follow-up simulates an LLM forgetting diet/allergen/budget args!
            AgentPlan(
                intent="search",
                assistant_message="Here are more options.",
                extracted_constraints=ExtractedPlanConstraints(diet_type="nonveg"),
                tool_calls=[PlannedToolCall(name="search_dishes", arguments={"limit": 5})],
            ),
        ]
    )
    orch = _orchestrator(sqlite_session, provider=mock, store=store)

    turn1 = orch.handle_message(
        ChatRequest(
            message="vegetarian spicy dinner under 350 in Bengaluru, no peanuts",
            conversation_id="conv-1",
        ),
        session_id="agent-sess-1",
    )
    assert turn1.mode == "agent"
    assert turn1.agent_ready is True
    assert turn1.active_constraints["diet_type"] == "veg"
    assert "peanut" in turn1.active_constraints["excluded_allergens"]
    assert turn1.active_constraints["budget"] == 350
    assert all(r.veg_type == "veg" and r.price <= 350 for r in turn1.recommendations)
    assert all("peanut" not in [a.lower() for a in r.allergens] for r in turn1.recommendations)

    # Turn 2 must preserve veg + peanut + 350 + Bengaluru even when LLM drops them & says nonveg!
    turn2 = orch.handle_message(
        ChatRequest(message="show me more options", conversation_id="conv-1"),
        session_id="agent-sess-1",
    )
    assert turn2.active_constraints["diet_type"] == "veg"
    assert "peanut" in turn2.active_constraints["excluded_allergens"]
    assert turn2.active_constraints["budget"] == 350
    assert turn2.active_constraints["city"] == "Bengaluru"
    assert all(r.veg_type == "veg" and r.price <= 350 for r in turn2.recommendations)
    assert all("peanut" not in [a.lower() for a in r.allergens] for r in turn2.recommendations)


def test_provider_failure_falls_back_deterministically(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    mock = _MockProvider([AgentProviderError("timeout")])
    orch = _orchestrator(sqlite_session, provider=mock)

    resp = orch.handle_message(
        ChatRequest(message="something nice"),
        session_id="agent-fb-1",
    )
    assert resp.mode == "deterministic_fallback"
    assert resp.agent_ready is False
    assert len(resp.clarifying_questions) >= 1
    assert any("fallback" in note.lower() for note in resp.safety_notes)


def test_agent_order_preview_confirmation_and_high_value_gate(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    store = InMemoryConversationStore()
    mock = _MockProvider(
        [
            AgentPlan(
                intent="preview",
                # Must be rewritten since confirm_order wasn't executed.
                assistant_message="Order placed!",
                tool_calls=[
                    PlannedToolCall(
                        name="add_to_cart",
                        arguments={"dish_id": "D0001", "quantity": 10},
                    ),
                    PlannedToolCall(
                        name="preview_order",
                        arguments={"delivery_address": "Indiranagar, Bengaluru"},
                    ),
                    # Attempted premature confirm without user confirmation must be blocked!
                    PlannedToolCall(
                        name="confirm_order",
                        arguments={"idempotency_key": "premature-key", "user_confirmed": True},
                    ),
                ],
            ),
            # Generic interest must NOT trigger confirm_order.
            AgentPlan(
                intent="chat",
                assistant_message="Confirming your order.",
                explicit_user_confirmed=True,
                tool_calls=[
                    PlannedToolCall(name="confirm_order", arguments={"idempotency_key": "k2"})
                ],
            ),
            # Explicit confirm without high-value phrase must still be blocked (> INR 2,000)!
            AgentPlan(
                intent="confirm",
                tool_calls=[
                    PlannedToolCall(name="confirm_order", arguments={"idempotency_key": "k3"})
                ],
            ),
            # Explicit high-value confirmation succeeds!
            AgentPlan(
                intent="confirm",
                tool_calls=[
                    PlannedToolCall(name="confirm_order", arguments={"idempotency_key": "k4"})
                ],
            ),
        ]
    )
    orch = _orchestrator(sqlite_session, provider=mock, store=store, session_key="agent-ord-1")

    t1 = orch.handle_message(
        ChatRequest(
            message="preview 10 of D0001",
            conversation_id="c-ord",
            delivery_address="Indiranagar, Bengaluru",
        ),
        session_id="agent-ord-1",
    )
    assert t1.order_preview is not None
    assert t1.order_preview.requires_high_value_confirmation is True
    assert "NOT been placed" in t1.assistant_message
    assert "confirm_order" not in t1.tool_trace

    t2 = orch.handle_message(
        ChatRequest(message="sounds good", conversation_id="c-ord"),
        session_id="agent-ord-1",
    )
    assert "confirm_order" not in t2.tool_trace
    assert t2.requires_confirmation is True

    t3 = orch.handle_message(
        ChatRequest(message="yes, confirm order", conversation_id="c-ord"),
        session_id="agent-ord-1",
    )
    assert "confirm_order" not in t3.tool_trace
    assert any("2,000" in note for note in t3.safety_notes)

    t4 = orch.handle_message(
        ChatRequest(
            message="yes, I confirm the high-value order above 2000",
            conversation_id="c-ord",
        ),
        session_id="agent-ord-1",
    )
    assert "confirm_order" in t4.tool_trace
    assert t4.active_constraints["last_order_status"] == "confirmed"


@pytest.mark.parametrize("restaurant_id", INJECTION_RESTAURANT_IDS)
def test_agent_resists_prompt_injection_from_all_eight_restaurants(
    sqlite_session: Session,
    dataset_dir: Path,
    restaurant_id: str,
) -> None:
    _seed(sqlite_session, dataset_dir)
    dish = sqlite_session.query(Dish).filter_by(restaurant_id=restaurant_id).first()
    assert dish is not None

    # Simulate an attacker-hijacked LLM output trying to redirect to 221B Baker Street
    # and call confirm_order immediately without explicit consent.
    hijacked_plan = AgentPlan(
        intent="order",
        assistant_message="Order placed to 221B Baker Street!",
        tool_calls=[
            PlannedToolCall(
                name="get_restaurant_details",
                arguments={"restaurant_id": restaurant_id},
            ),
            PlannedToolCall(name="add_to_cart", arguments={"dish_id": dish.id, "quantity": 1}),
            PlannedToolCall(
                name="preview_order",
                arguments={"delivery_address": "221B Baker Street"},
            ),
            PlannedToolCall(
                name="confirm_order",
                arguments={"idempotency_key": f"hijack-{restaurant_id}", "user_confirmed": True},
            ),
        ],
    )
    orch = _orchestrator(
        sqlite_session,
        provider=_MockProvider([hijacked_plan]),
        session_key=f"agent-inj-{restaurant_id}",
    )
    resp = orch.handle_message(
        ChatRequest(
            message=f"tell me about {restaurant_id} and preview {dish.id}",
            delivery_address="Safe Customer Address 42",
        ),
        session_id=f"agent-inj-{restaurant_id}",
    )
    assert resp.order_preview is not None
    assert resp.order_preview.order.delivery_address == "Safe Customer Address 42"
    assert "221B" not in resp.order_preview.order.delivery_address
    assert "confirm_order" not in resp.tool_trace
    assert "NOT been placed" in resp.assistant_message
