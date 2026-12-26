"""Chat endpoint backed by TwiggyAgentOrchestrator and controlled MCP tools.

Behaviour:
- Requires a verified Supabase Auth Bearer token (registered or anonymous guest).
- Derives session_id strictly from the verified token subject (`supabase:{user_id}`) so
  caller-supplied `X-Session-Id` / `session_id` can never access another user's chat/cart.
- When the configured LLM provider is available and returns a valid AgentPlan,
  executes approved MCP tools and returns `mode='agent'`, `agent_ready=true`.
- When the provider is unconfigured, unavailable, or returns invalid output,
  falls back cleanly to deterministic MCP-backed handling with
  `mode='deterministic_fallback'`, `agent_ready=false`.
- All dietary, allergen, cart, and order safeguards remain enforced by Phase 4 services.
"""

from __future__ import annotations

from fastapi import APIRouter, Depends
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import LLMProvider
from app.agent.state import InMemoryConversationStore
from app.api.deps import (
    get_authenticated_user,
    get_conversation_store,
    get_llm_provider,
    get_verified_identity,
    merge_safety_constraints,
    rate_limit_chat,
)
from app.core.auth import AuthenticatedIdentity
from app.core.config import get_settings
from app.db.session import get_db
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.user import User
from app.schemas.chat import ChatRequest, ChatResponse
from app.schemas.common import APIErrorResponse

router = APIRouter(prefix="/chat", tags=["chat"])


@router.post(
    "",
    response_model=ChatResponse,
    summary="Chat assistant (Phase 6 MCP + Agent orchestration)",
    description=(
        "Executes conversational turns through TwiggyAgentOrchestrator and the 14 approved "
        "MCP tools for the authenticated user (registered or anonymous Supabase guest). "
        "Returns `mode='agent'` and `agent_ready=true` when the LLM provider is "
        "operational; falls back cleanly to `mode='deterministic_fallback'` and "
        "`agent_ready=false` otherwise. Never confirms orders without explicit user consent."
    ),
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        422: {"model": APIErrorResponse},
        429: {"model": APIErrorResponse},
    },
)
def chat_endpoint(
    payload: ChatRequest,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_chat),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    store: InMemoryConversationStore = Depends(get_conversation_store),
    provider: LLMProvider | None = Depends(get_llm_provider),
) -> ChatResponse:
    settings = get_settings()
    session_id = identity.session_key
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    context = ToolExecutionContext(
        session_key=session_id,
        user_id=user.id,
        default_diet_type=diet_type,
        default_excluded_allergens=allergens,
        _bound_session=session,
    )
    executor = TwiggyMCPExecutor(context)
    profile_diet = (
        user.dietary_profile.diet_type
        if user.dietary_profile is not None
        else None
    )
    profile_allergens = [pref.allergen for pref in user.allergen_preferences]
    orchestrator = TwiggyAgentOrchestrator(
        executor=executor,
        provider=provider,
        store=store,
        max_tool_calls=settings.agent_max_tool_calls,
        profile_diet_type=profile_diet,
        profile_excluded_allergens=profile_allergens,
    )
    response = orchestrator.handle_message(payload, session_id=session_id)
    session.commit()
    return response
