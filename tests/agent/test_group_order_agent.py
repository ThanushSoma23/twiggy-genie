"""Agent tests for Group Celebration Order intent and per-recipient context isolation."""

from __future__ import annotations

from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.state import InMemoryConversationStore
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.schemas.chat import ChatRequest
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


def _make_orch(
    session: Session,
    dataset_dir: Path,
    *,
    allergens: list[str] | None = None,
) -> TwiggyAgentOrchestrator:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)
    ctx = ToolExecutionContext(
        session_key="grp-agent-sess",
        default_excluded_allergens=list(allergens or []),
        _bound_session=session,
    )
    return TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=None,
        store=InMemoryConversationStore(),
        profile_excluded_allergens=allergens,
    )


def test_group_order_natural_request_triggers_kickoff(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    orch = _make_orch(sqlite_session, dataset_dir)
    resp = orch.handle_message(
        ChatRequest(
            message=(
                "I am hosting a birthday party and want to order food for friends "
                "in different cities."
            )
        ),
        session_id="grp-agent-sess",
    )
    lower = resp.assistant_message.lower()
    assert "group" in lower or "recipient" in lower or "who" in lower
    assert resp.clarifying_questions


def test_recipient_switch_isolates_context_and_preserves_allergies(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    orch = _make_orch(sqlite_session, dataset_dir, allergens=["peanuts"])

    # Turn 1: Rahul in Hyderabad wants Biryani under ₹350
    t1 = orch.handle_message(
        ChatRequest(
            message="Find biryani under 350",
            city="Hyderabad",
            group_order_id="grp-test-1",
            group_order_name="Birthday Feast",
            group_occasion="Birthday",
            active_recipient_id="rcp-rahul",
            active_recipient_name="Rahul",
            active_recipient_city="Hyderabad",
        ),
        session_id="grp-agent-sess",
    )
    cid = t1.conversation_id
    assert t1.recommendations
    assert all("peanuts" not in [a.lower() for a in d.allergens] for d in t1.recommendations)

    # Turn 2: Switch to Priya in Mumbai — must NOT inherit Rahul's Hyderabad city or biryani/budget
    t2 = orch.handle_message(
        ChatRequest(
            conversation_id=cid,
            message="Show paneer",
            city="Mumbai",
            group_order_id="grp-test-1",
            group_order_name="Birthday Feast",
            group_occasion="Birthday",
            active_recipient_id="rcp-priya",
            active_recipient_name="Priya",
            active_recipient_city="Mumbai",
        ),
        session_id="grp-agent-sess",
    )
    assert t2.recommendations
    assert all("peanuts" not in [a.lower() for a in d.allergens] for d in t2.recommendations)
    assert all(d.restaurant_id != "" for d in t2.recommendations)
    assert t1.active_constraints["city"] == "Hyderabad"
    assert t1.active_constraints["active_recipient_id"] == "rcp-rahul"
    assert t2.active_constraints["active_recipient_id"] == "rcp-priya"
    assert t2.active_constraints["city"] == "Mumbai"
    assert "peanut" in t2.active_constraints["excluded_allergens"]
