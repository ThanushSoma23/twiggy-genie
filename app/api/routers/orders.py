"""Order preview, confirmation, status, and history endpoints."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authenticated_user,
    get_order_service,
    get_verified_identity,
    merge_safety_constraints,
    rate_limit_write,
)
from app.core.auth import AuthenticatedIdentity
from app.core.exceptions import ValidationError
from app.db.session import get_db
from app.models.user import User
from app.schemas.common import APIErrorResponse
from app.schemas.order import (
    ETAEstimateRead,
    OrderConfirmRequest,
    OrderConfirmResponse,
    OrderListResponse,
    OrderPreviewGroupRead,
    OrderPreviewRequest,
    OrderPreviewResponse,
    OrderRead,
)
from app.services.order_service import OrderService

router = APIRouter(prefix="/orders", tags=["orders"])


@router.post(
    "/preview",
    response_model=OrderPreviewResponse,
    summary="Preview order",
    description=(
        "Revalidates the active cart and creates a `pending_confirmation` order preview "
        "with a single-use confirmation token and provisional ETA. Never confirms an order."
    ),
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        409: {"model": APIErrorResponse},
        422: {"model": APIErrorResponse},
        429: {"model": APIErrorResponse},
    },
)
def preview_order(
    payload: OrderPreviewRequest,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    order_service: OrderService = Depends(get_order_service),
) -> OrderPreviewResponse:
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    result = order_service.preview_order(
        identity.session_key,
        delivery_address=payload.delivery_address,
        delivery_lat=payload.delivery_lat,
        delivery_lng=payload.delivery_lng,
        user_id=user.id,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
        destinations=(
            [d.model_dump() for d in payload.destinations] if payload.destinations else None
        ),
        group_order_id=payload.group_order_id,
        group_order_name=payload.group_order_name,
        group_occasion=payload.group_occasion,
    )
    session.commit()
    return OrderPreviewResponse(
        order=OrderRead.model_validate(result.order),
        confirmation_token=result.confirmation_token,
        eta=ETAEstimateRead(
            prep_minutes=result.eta.prep_minutes,
            travel_minutes=result.eta.travel_minutes,
            total_eta_minutes=result.eta.total_eta_minutes,
            distance_km=result.eta.distance_km,
            is_provisional=result.eta.is_provisional,
            provider_name=result.eta.provider_name,
            estimate_label=result.eta.estimate_label,
            disclaimer=result.eta.disclaimer,
        ),
        requires_high_value_confirmation=result.requires_high_value_confirmation,
        high_value_threshold=result.high_value_threshold,
        safety_disclaimer=result.safety_disclaimer,
        orders=[
            OrderPreviewGroupRead(
                order=OrderRead.model_validate(grp.order),
                confirmation_token=grp.confirmation_token,
                eta=ETAEstimateRead(
                    prep_minutes=grp.eta.prep_minutes,
                    travel_minutes=grp.eta.travel_minutes,
                    total_eta_minutes=grp.eta.total_eta_minutes,
                    distance_km=grp.eta.distance_km,
                    is_provisional=grp.eta.is_provisional,
                    provider_name=grp.eta.provider_name,
                    estimate_label=grp.eta.estimate_label,
                    disclaimer=grp.eta.disclaimer,
                ),
                requires_high_value_confirmation=grp.requires_high_value_confirmation,
            )
            for grp in (result.groups or [])
        ],
        combined_subtotal=result.combined_subtotal,
        combined_delivery_fee=result.combined_delivery_fee,
        combined_tax=result.combined_tax,
        combined_total_amount=result.combined_total_amount,
        is_multi_restaurant=result.is_multi_restaurant,
    )


@router.post(
    "/confirm",
    response_model=OrderConfirmResponse,
    summary="Confirm order",
    description=(
        "Confirms a previewed order. Requires explicit `user_confirmed=true`, valid "
        "single-use `confirmation_token`, idempotency key (body or `Idempotency-Key` header), "
        "and `high_value_confirmed=true` when total exceeds INR 2,000."
    ),
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        409: {"model": APIErrorResponse},
        422: {"model": APIErrorResponse},
        429: {"model": APIErrorResponse},
    },
)
def confirm_order(
    payload: OrderConfirmRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    order_service: OrderService = Depends(get_order_service),
) -> OrderConfirmResponse:
    idem_key = (idempotency_key_header or payload.idempotency_key or "").strip()
    if not idem_key:
        raise ValidationError(
            "Provide an idempotency key via 'Idempotency-Key' header or 'idempotency_key' field."
        )
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    result = order_service.confirm_order(
        order_id=payload.order_id,
        confirmation_token=payload.confirmation_token,
        idempotency_key=idem_key,
        user_confirmed=payload.user_confirmed,
        high_value_confirmed=payload.high_value_confirmed,
        user_id=user.id,
        session_key=identity.session_key,
        delivery_address=payload.delivery_address,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
    )
    session.commit()
    return OrderConfirmResponse(
        order=OrderRead.model_validate(result.order),
        replayed=result.replayed,
        orders=[OrderRead.model_validate(o) for o in (result.orders or [result.order])],
    )


@router.get(
    "",
    response_model=OrderListResponse,
    summary="List orders",
    description="Returns order history for the authenticated user.",
    responses={401: {"model": APIErrorResponse}, 403: {"model": APIErrorResponse}},
)
def list_orders(
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_authenticated_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderListResponse:
    orders = order_service.list_user_orders(user.id, limit=limit, offset=offset)
    total = order_service.count_user_orders(user.id)
    return OrderListResponse(
        items=[OrderRead.model_validate(order) for order in orders],
        total=total,
        limit=limit,
        offset=offset,
    )


@router.get(
    "/{order_id}",
    response_model=OrderRead,
    summary="Get order status",
    description=(
        "Returns details and line items for a single order owned by the active user or session."
    ),
    responses={
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
    },
)
def get_order(
    order_id: uuid.UUID,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    user: User = Depends(get_authenticated_user),
    order_service: OrderService = Depends(get_order_service),
) -> OrderRead:
    order = order_service.get_order_status(order_id)
    order_service.assert_order_owner(
        order,
        user_id=user.id,
        session_key=identity.session_key,
    )
    return OrderRead.model_validate(order)
