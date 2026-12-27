"""Authenticated REST API endpoints for Group Celebration Orders."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Header, Query
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authenticated_user,
    get_verified_identity,
    merge_safety_constraints,
    rate_limit_write,
)
from app.core.auth import AuthenticatedIdentity
from app.core.exceptions import ValidationError
from app.db.session import get_db
from app.models.order import Order
from app.models.user import User
from app.schemas.common import APIErrorResponse, DietType
from app.schemas.dish import DishRead, DishSearchResponse
from app.schemas.group_order import (
    GroupDishAssignmentRequest,
    GroupOrderConfirmRequest,
    GroupOrderConfirmResponse,
    GroupOrderCreateRequest,
    GroupOrderListResponse,
    GroupOrderPreviewRequest,
    GroupOrderPreviewResponse,
    GroupOrderRead,
    GroupOrderUpdateRequest,
    GroupRecipientCreateRequest,
    GroupRecipientRead,
    GroupRecipientUpdateRequest,
)
from app.schemas.order import ETAEstimateRead, OrderPreviewGroupRead, OrderRead
from app.schemas.restaurant import RestaurantListResponse, RestaurantRead
from app.services.group_order_service import GroupOrderRecord, GroupOrderService

router = APIRouter(prefix="/group-orders", tags=["group-orders"])


def _to_group_read(record: GroupOrderRecord) -> GroupOrderRead:
    recipients = [
        GroupRecipientRead(
            id=r.id,
            name=r.name,
            phone=r.phone,
            city=r.city,
            address=r.address,
            instructions=r.instructions,
            lat=r.lat,
            lng=r.lng,
            diet_type=DietType(r.diet_type) if r.diet_type in {d.value for d in DietType} else None,
            excluded_allergens=list(r.excluded_allergens),
            assigned_dish_ids=[
                did for did, rid in record.item_assignments.items() if rid == r.id
            ],
        )
        for r in record.recipients
    ]
    return GroupOrderRead(
        id=record.id,
        name=record.name,
        occasion=record.occasion,
        status=record.status,
        active_recipient_id=record.active_recipient_id,
        recipients=recipients,
        item_assignments=dict(record.item_assignments),
        checkout_group_id=record.checkout_group_id,
        created_at=record.created_at,
        updated_at=record.updated_at,
    )


def _confirmed_to_group_read(group_id: str, orders: list[Order]) -> GroupOrderRead:
    first_summary = (orders[0].safety_summary or {}) if orders else {}
    recipients_by_id: dict[str, GroupRecipientRead] = {}
    assignments: dict[str, str] = {}
    for ord_obj in orders:
        s = ord_obj.safety_summary or {}
        rid = str(s.get("recipient_id") or s.get("destination_id") or ord_obj.id)
        if rid not in recipients_by_id:
            recipients_by_id[rid] = GroupRecipientRead(
                id=rid,
                name=str(s.get("recipient_name") or s.get("destination_label") or "Recipient"),
                phone=str(s.get("recipient_phone") or ""),
                city=str(s.get("recipient_city") or ""),
                address=ord_obj.delivery_address,
                instructions=str(s.get("delivery_instructions") or ""),
                lat=ord_obj.delivery_lat,
                lng=ord_obj.delivery_lng,
                assigned_dish_ids=[],
            )
        for item in ord_obj.items:
            recipients_by_id[rid].assigned_dish_ids.append(item.dish_id)
            assignments[item.dish_id] = rid
    return GroupOrderRead(
        id=group_id,
        name=str(first_summary.get("group_order_name") or "Group Order"),
        occasion=str(first_summary.get("group_occasion") or "Celebration"),
        status="confirmed",
        recipients=list(recipients_by_id.values()),
        item_assignments=assignments,
        checkout_group_id=str(first_summary.get("checkout_group_id") or ""),
        orders=[OrderRead.model_validate(o) for o in orders],
        created_at=orders[0].created_at if orders else None,
        updated_at=orders[0].updated_at if orders else None,
    )


@router.post(
    "",
    response_model=GroupOrderRead,
    summary="Create a group celebration order",
    responses={401: {"model": APIErrorResponse}, 422: {"model": APIErrorResponse}},
)
def create_group_order(
    payload: GroupOrderCreateRequest,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    record = service.create_group(
        user.id,
        name=payload.name,
        occasion=payload.occasion,
        recipients=[r.model_dump() for r in payload.recipients],
    )
    return _to_group_read(record)


@router.get(
    "",
    response_model=GroupOrderListResponse,
    summary="List draft and confirmed group orders for the authenticated user",
    responses={401: {"model": APIErrorResponse}},
)
def list_group_orders(
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderListResponse:
    service = GroupOrderService(session)
    drafts = [_to_group_read(r) for r in service.list_drafts(user.id)]
    confirmed = [
        _confirmed_to_group_read(gid, ords) for gid, ords in service.list_confirmed_groups(user.id)
    ]
    return GroupOrderListResponse(drafts=drafts, confirmed_groups=confirmed)


@router.get(
    "/{group_id}",
    response_model=GroupOrderRead,
    summary="Get a group order owned by the authenticated user",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def get_group_order(
    group_id: str,
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    record = service.get_group(group_id, user.id)
    return _to_group_read(record)


@router.patch(
    "/{group_id}",
    response_model=GroupOrderRead,
    summary="Update group order metadata or active recipient",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def update_group_order(
    group_id: str,
    payload: GroupOrderUpdateRequest,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    record = service.update_group(
        group_id,
        user.id,
        name=payload.name,
        occasion=payload.occasion,
        active_recipient_id=payload.active_recipient_id,
    )
    return _to_group_read(record)


@router.post(
    "/{group_id}/recipients",
    response_model=GroupOrderRead,
    summary="Add a recipient to a group order",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def add_recipient(
    group_id: str,
    payload: GroupRecipientCreateRequest,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    service.add_recipient(
        group_id,
        user.id,
        name=payload.name,
        phone=payload.phone,
        city=payload.city,
        address=payload.address,
        instructions=payload.instructions,
        lat=payload.lat,
        lng=payload.lng,
        diet_type=payload.diet_type,
        excluded_allergens=payload.excluded_allergens,
    )
    return _to_group_read(service.get_group(group_id, user.id))


@router.patch(
    "/{group_id}/recipients/{recipient_id}",
    response_model=GroupOrderRead,
    summary="Edit a recipient inside a group order",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def update_recipient(
    group_id: str,
    recipient_id: str,
    payload: GroupRecipientUpdateRequest,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    service.update_recipient(
        group_id,
        recipient_id,
        user.id,
        name=payload.name,
        phone=payload.phone,
        city=payload.city,
        address=payload.address,
        instructions=payload.instructions,
        lat=payload.lat,
        lng=payload.lng,
        diet_type=payload.diet_type,
        excluded_allergens=payload.excluded_allergens,
    )
    return _to_group_read(service.get_group(group_id, user.id))


@router.delete(
    "/{group_id}/recipients/{recipient_id}",
    response_model=GroupOrderRead,
    summary="Remove a recipient from a group order",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def remove_recipient(
    group_id: str,
    recipient_id: str,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    record = service.remove_recipient(group_id, recipient_id, user.id)
    return _to_group_read(record)


@router.put(
    "/{group_id}/assignments",
    response_model=GroupOrderRead,
    summary="Assign a dish to a specific recipient",
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
    },
)
def assign_dish(
    group_id: str,
    payload: GroupDishAssignmentRequest,
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderRead:
    service = GroupOrderService(session)
    record = service.assign_dish(
        group_id,
        user.id,
        dish_id=payload.dish_id,
        recipient_id=payload.recipient_id,
    )
    return _to_group_read(record)


@router.get(
    "/{group_id}/recipients/{recipient_id}/restaurants",
    response_model=RestaurantListResponse,
    summary="Search nearby restaurants within 10 km for a recipient",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def search_recipient_restaurants(
    group_id: str,
    recipient_id: str,
    cuisine: str | None = Query(default=None),
    query: str | None = Query(default=None),
    limit: int = Query(default=25, ge=1, le=25),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> RestaurantListResponse:
    service = GroupOrderService(session)
    rows, total, ref_lat, ref_lng = service.search_recipient_restaurants(
        group_id,
        recipient_id,
        user.id,
        cuisine=cuisine,
        query=query,
        limit=limit,
    )
    serialized: list[RestaurantRead] = []
    for rest, dist in rows:
        dto = RestaurantRead.model_validate(rest)
        dto.distance_km = dist
        serialized.append(dto)
    return RestaurantListResponse(
        items=serialized,
        total=total,
        limit=min(limit, 25),
        offset=0,
        radius_km=10.0,
        reference_lat=ref_lat,
        reference_lng=ref_lng,
    )


@router.get(
    "/{group_id}/recipients/{recipient_id}/dishes",
    response_model=DishSearchResponse,
    summary="Search dishes within 10 km for a recipient honoring diet and allergies",
    responses={401: {"model": APIErrorResponse}, 404: {"model": APIErrorResponse}},
)
def search_recipient_dishes(
    group_id: str,
    recipient_id: str,
    query: str | None = Query(default=None),
    max_price: int | None = Query(default=None, gt=0),
    sort_by: str = Query(default="distance"),
    limit: int = Query(default=25, ge=1, le=25),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> DishSearchResponse:
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=None,
        requested_allergens=[],
    )
    service = GroupOrderService(session)
    result = service.search_recipient_dishes(
        group_id,
        recipient_id,
        user.id,
        query=query,
        global_diet_type=diet_type,
        global_excluded_allergens=allergens,
        max_price=max_price,
        sort_by=sort_by,
        limit=limit,
    )
    return DishSearchResponse(
        items=[DishRead.model_validate(d) for d in result.items],
        total=result.total,
        rejected_count=result.rejected_count,
        limit=min(limit, 25),
        offset=0,
        safety_disclaimer=result.safety_disclaimer,
    )


@router.post(
    "/{group_id}/preview",
    response_model=GroupOrderPreviewResponse,
    summary="Preview combined checkout across all recipients in a group order",
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        409: {"model": APIErrorResponse},
    },
)
def preview_group_order(
    group_id: str,
    payload: GroupOrderPreviewRequest,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderPreviewResponse:
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    service = GroupOrderService(session)
    result = service.preview_group_order(
        group_id,
        user.id,
        identity.session_key,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
    )
    session.commit()
    return GroupOrderPreviewResponse(
        group_order_id=group_id,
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
    "/{group_id}/confirm",
    response_model=GroupOrderConfirmResponse,
    summary="Atomically confirm all destination orders in a group order",
    responses={
        400: {"model": APIErrorResponse},
        401: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        409: {"model": APIErrorResponse},
    },
)
def confirm_group_order(
    group_id: str,
    payload: GroupOrderConfirmRequest,
    idempotency_key_header: str | None = Header(default=None, alias="Idempotency-Key"),
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
) -> GroupOrderConfirmResponse:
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
    service = GroupOrderService(session)
    result = service.confirm_group_order(
        group_id,
        user.id,
        identity.session_key,
        order_id=payload.order_id,
        confirmation_token=payload.confirmation_token,
        idempotency_key=idem_key,
        user_confirmed=payload.user_confirmed,
        high_value_confirmed=payload.high_value_confirmed,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
    )
    session.commit()
    return GroupOrderConfirmResponse(
        group_order_id=group_id,
        order=OrderRead.model_validate(result.order),
        replayed=result.replayed,
        orders=[OrderRead.model_validate(o) for o in (result.orders or [result.order])],
    )
