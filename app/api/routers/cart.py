"""Shopping cart endpoints delegating all rules to CartService."""

from __future__ import annotations

from fastapi import APIRouter, Depends, status
from sqlalchemy.orm import Session

from app.api.deps import (
    get_authenticated_user,
    get_cart_service,
    get_verified_identity,
    merge_safety_constraints,
    rate_limit_write,
)
from app.core.auth import AuthenticatedIdentity
from app.core.exceptions import NotFoundError
from app.db.session import get_db
from app.models.cart import Cart
from app.models.user import User
from app.schemas.cart import (
    CartItemAddRequest,
    CartItemUpdateRequest,
    CartRead,
    CartSummaryResponse,
)
from app.schemas.common import APIErrorResponse
from app.services.cart_service import CartService

router = APIRouter(prefix="/cart", tags=["cart"])


def _build_cart_summary(
    cart: Cart,
    cart_service: CartService,
    user: User | None,
    *,
    requested_diet=None,
    requested_allergens=None,
) -> CartSummaryResponse:
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=requested_diet,
        requested_allergens=requested_allergens,
    )
    report = cart_service.revalidate_cart(
        cart,
        diet_type=diet_type,
        excluded_allergens=allergens,
        require_non_empty=False,
    )
    return CartSummaryResponse(
        cart=CartRead.model_validate(cart),
        item_count=report.item_count,
        subtotal=report.subtotal,
        valid=report.valid,
        validation_errors=report.errors,
        restaurant_ids=report.restaurant_ids,
        safety_disclaimer=report.safety_disclaimer,
    )


def _resolve_dish_id_for_cart_item(cart: Cart, item_id: str) -> str:
    cleaned = item_id.strip()
    for item in cart.items:
        if str(item.id) == cleaned or item.dish_id == cleaned:
            return item.dish_id
    raise NotFoundError(f"Cart item '{cleaned}' was not found in the active cart.")


@router.get(
    "",
    response_model=CartSummaryResponse,
    summary="Get active cart",
    description="Retrieves and revalidates the authenticated user's cart.",
    responses={401: {"model": APIErrorResponse}, 403: {"model": APIErrorResponse}},
)
def get_cart(
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    cart_service: CartService = Depends(get_cart_service),
) -> CartSummaryResponse:
    cart = cart_service.get_cart(identity.session_key, user_id=user.id)
    session.commit()
    return _build_cart_summary(cart, cart_service, user)


@router.post(
    "/items",
    response_model=CartSummaryResponse,
    status_code=status.HTTP_201_CREATED,
    summary="Add item to cart",
    description=(
        "Adds a dish to the active cart enforcing open status, "
        "dietary/allergen safety, quantity limits, and budget limits. "
        "Dishes from multiple restaurants are supported in one cart."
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
def add_cart_item(
    payload: CartItemAddRequest,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    cart_service: CartService = Depends(get_cart_service),
) -> CartSummaryResponse:
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    cart = cart_service.add_item(
        identity.session_key,
        payload.dish_id,
        payload.quantity,
        user_id=user.id,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
    )
    session.commit()
    return _build_cart_summary(
        cart,
        cart_service,
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )


@router.patch(
    "/items/{item_id}",
    response_model=CartSummaryResponse,
    summary="Update cart item quantity",
    description="Updates an item's quantity by cart item UUID or dish ID with full revalidation.",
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
def update_cart_item(
    item_id: str,
    payload: CartItemUpdateRequest,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    cart_service: CartService = Depends(get_cart_service),
) -> CartSummaryResponse:
    cart = cart_service.get_cart(identity.session_key, user_id=user.id)
    dish_id = _resolve_dish_id_for_cart_item(cart, item_id)
    diet_type, allergens = merge_safety_constraints(
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )
    updated_cart = cart_service.update_item(
        identity.session_key,
        dish_id,
        payload.quantity,
        diet_type=diet_type,
        excluded_allergens=allergens,
        budget_limit=payload.budget_limit,
    )
    session.commit()
    return _build_cart_summary(
        updated_cart,
        cart_service,
        user,
        requested_diet=payload.diet_type,
        requested_allergens=payload.excluded_allergens,
    )


@router.delete(
    "/items/{item_id}",
    response_model=CartSummaryResponse,
    summary="Remove item from cart",
    description="Removes a cart item by UUID or dish ID and resets restaurant lock if empty.",
    responses={
        401: {"model": APIErrorResponse},
        403: {"model": APIErrorResponse},
        404: {"model": APIErrorResponse},
        409: {"model": APIErrorResponse},
        429: {"model": APIErrorResponse},
    },
)
def delete_cart_item(
    item_id: str,
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    _rate_limit: None = Depends(rate_limit_write),
    user: User = Depends(get_authenticated_user),
    session: Session = Depends(get_db),
    cart_service: CartService = Depends(get_cart_service),
) -> CartSummaryResponse:
    cart = cart_service.get_cart(identity.session_key, user_id=user.id)
    dish_id = _resolve_dish_id_for_cart_item(cart, item_id)
    updated_cart = cart_service.remove_item(identity.session_key, dish_id)
    session.commit()
    return _build_cart_summary(updated_cart, cart_service, user)
