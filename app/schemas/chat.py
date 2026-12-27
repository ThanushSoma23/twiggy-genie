"""Chat API contract schemas (Phase 5 deterministic response; Phase 6 will add LLM agent)."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field

from app.schemas.cart import CartSummaryResponse
from app.schemas.common import DietType
from app.schemas.dish import DishRead
from app.schemas.order import OrderPreviewResponse

ExploreMode = Literal["veg", "nonveg"]


class ChatRequest(BaseModel):
    message: str = Field(min_length=1, max_length=2000)
    conversation_id: str | None = Field(default=None, max_length=128)
    session_id: str | None = Field(default=None, max_length=128)
    city: str | None = Field(default=None, max_length=100)
    delivery_address: str | None = Field(default=None, max_length=500)
    delivery_lat: float | None = Field(default=None, ge=-90.0, le=90.0)
    delivery_lng: float | None = Field(default=None, ge=-180.0, le=180.0)
    diet_type: DietType | None = None
    explore_mode: ExploreMode | None = Field(
        default=None,
        description="Optional frontend Veg/Non-Veg exploration toggle ('veg' | 'nonveg').",
    )
    excluded_allergens: list[str] = Field(default_factory=list)
    max_price: int | None = Field(default=None, gt=0)
    group_order_id: str | None = Field(default=None, max_length=64)
    group_order_name: str | None = Field(default=None, max_length=120)
    group_occasion: str | None = Field(default=None, max_length=64)
    active_recipient_id: str | None = Field(default=None, max_length=64)
    active_recipient_name: str | None = Field(default=None, max_length=120)
    active_recipient_city: str | None = Field(default=None, max_length=100)


class ChatResponse(BaseModel):
    """Structured chat contract shared with Floot and Phase 6 AI agent orchestration."""

    conversation_id: str
    session_id: str
    mode: str = Field(
        default="deterministic_preview",
        description=(
            "Handler mode: 'agent' when LLM orchestration succeeded, "
            "'deterministic_fallback' when provider was unavailable or failed."
        ),
    )
    agent_ready: bool = Field(
        default=False,
        description="True only when live agent orchestration handled the turn successfully.",
    )
    assistant_message: str
    recommendations: list[DishRead] = Field(default_factory=list)
    clarifying_questions: list[str] = Field(default_factory=list)
    safety_notes: list[str] = Field(default_factory=list)
    cart: CartSummaryResponse | None = None
    order_preview: OrderPreviewResponse | None = None
    requires_confirmation: bool = False
    explore_mode: ExploreMode | None = None
    pending_mode_switch: dict[str, Any] | None = None
    tool_trace: list[str] = Field(default_factory=list)
    active_constraints: dict[str, Any] = Field(default_factory=dict)
    safety_disclaimer: str
