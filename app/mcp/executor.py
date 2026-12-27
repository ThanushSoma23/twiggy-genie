"""Controlled MCP tool executor delegating strictly to Phase 4 backend services.

Guarantees:
- Zero duplicated dietary, allergen, cart, ETA, or order logic.
- Managed DB sessions per tool call; no raw SQL or credentials exposed.
- Saved user allergen exclusions are always unioned (never silently dropped).
- Restaurant descriptions are sandboxed inside `<untrusted_restaurant_data>`.
- Structured safe error responses (never stack traces or SQL details).
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from typing import Any

from pydantic import BaseModel
from pydantic import ValidationError as PydanticValidationError

from app.core.exceptions import NotFoundError, TwiggyGenieError
from app.core.logging import redact_secrets
from app.core.security import UNTRUSTED_RESTAURANT_DATA_NOTICE
from app.mcp.context import ToolExecutionContext
from app.mcp.schemas import (
    AddToCartInput,
    CalculateDeliveryETAInput,
    CalculateDeliveryETAOutput,
    CartToolOutput,
    CheckAllergensInput,
    CheckDietaryConstraintsInput,
    ConfirmOrderInput,
    ConfirmOrderOutput,
    GetCartInput,
    GetMenuInput,
    GetMenuOutput,
    GetOrderStatusInput,
    GetOrderStatusOutput,
    GetRestaurantDetailsInput,
    GetRestaurantDetailsOutput,
    PreviewOrderInput,
    PreviewOrderOutput,
    RemoveFromCartInput,
    SafetyCheckOutput,
    SearchDishesInput,
    SearchDishesOutput,
    SearchRestaurantsInput,
    SearchRestaurantsOutput,
    UpdateCartInput,
    error_dict,
)
from app.repositories.user_repository import UserRepository
from app.schemas.cart import CartRead, CartSummaryResponse
from app.schemas.common import DietType
from app.schemas.dish import DishRead
from app.schemas.order import ETAEstimateRead, OrderPreviewResponse, OrderRead
from app.schemas.restaurant import RestaurantDetailResponse, RestaurantRead
from app.services.cart_service import CartService
from app.services.dish_service import DishService
from app.services.eta_service import ETAService
from app.services.order_service import OrderService
from app.services.restaurant_service import RestaurantService
from app.services.safety_service import SafetyService, normalize_allergens

logger = logging.getLogger(__name__)

TOOL_NAMES: tuple[str, ...] = (
    "search_restaurants",
    "get_restaurant_details",
    "get_menu",
    "search_dishes",
    "check_dietary_constraints",
    "check_allergens",
    "add_to_cart",
    "update_cart",
    "remove_from_cart",
    "get_cart",
    "calculate_delivery_eta",
    "preview_order",
    "confirm_order",
    "get_order_status",
)


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    input_model: type[BaseModel]
    handler: Callable[[TwiggyMCPExecutor, BaseModel], dict[str, Any]]


def _effective_safety(
    session: Any,
    context: ToolExecutionContext,
    *,
    requested_diet: DietType | str | None,
    requested_allergens: Sequence[str] | None,
) -> tuple[DietType | str | None, list[str]]:
    saved_allergens: list[str] = list(context.default_excluded_allergens)
    saved_diet: DietType | str | None = context.default_diet_type

    if context.user_id is not None:
        user = UserRepository(session).get_by_id(context.user_id)
        if user is not None:
            if user.dietary_profile is not None and saved_diet is None:
                saved_diet = user.dietary_profile.diet_type
            saved_allergens.extend(pref.allergen for pref in user.allergen_preferences)

    merged_allergens = normalize_allergens([*saved_allergens, *(requested_allergens or [])])
    effective_diet = requested_diet if requested_diet is not None else saved_diet
    return effective_diet, merged_allergens


def _cart_summary_dict(
    cart_service: CartService,
    cart: Any,
    *,
    diet_type: DietType | str | None,
    excluded_allergens: list[str],
) -> CartSummaryResponse:
    report = cart_service.revalidate_cart(
        cart,
        diet_type=diet_type,
        excluded_allergens=excluded_allergens,
        require_non_empty=False,
    )
    return CartSummaryResponse(
        cart=CartRead.model_validate(cart),
        item_count=report.item_count,
        subtotal=report.subtotal,
        valid=report.valid,
        validation_errors=report.errors,
        safety_disclaimer=report.safety_disclaimer,
    )


class TwiggyMCPExecutor:
    """Executes all 14 approved MCP tools via Phase 4 services."""

    def __init__(self, context: ToolExecutionContext) -> None:
        self.context = context

    def validate_tool_arguments(
        self, name: str, arguments: dict[str, Any] | None = None
    ) -> tuple[bool, str | None]:
        """Validate tool arguments against the registered Pydantic schema without executing."""
        spec = _TOOL_SPECS.get(name)
        if spec is None:
            return False, f"Tool '{name}' is not registered."
        try:
            spec.input_model.model_validate(arguments or {})
        except PydanticValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
            )
            return False, details
        return True, None

    def get_catalog_overview(self) -> dict[str, list[str]]:
        """Return compact authoritative cities, cuisines, and base dish names from the database."""
        from sqlalchemy import select

        from app.models.dish import Dish
        from app.models.restaurant import Restaurant

        with self.context.managed_session() as session:
            cities = sorted(
                {
                    str(c).strip()
                    for c in session.execute(select(Restaurant.city).distinct()).scalars()
                    if c and str(c).strip()
                }
            )
            cuisines = sorted(
                {
                    str(c).strip()
                    for c in session.execute(select(Restaurant.cuisine).distinct()).scalars()
                    if c and str(c).strip()
                }
            )
            raw_names = session.execute(select(Dish.name).distinct()).scalars().all()
            base_names = sorted(
                {
                    str(n).split(" (")[0].strip()
                    for n in raw_names
                    if n and str(n).strip()
                }
            )
        return {"cities": cities, "cuisines": cuisines, "dishes": base_names}

    def execute_tool(self, name: str, arguments: dict[str, Any] | None = None) -> dict[str, Any]:
        """Validate arguments and dispatch to the matching tool handler safely."""
        spec = _TOOL_SPECS.get(name)
        if spec is None:
            return error_dict("unknown_tool", f"Tool '{name}' is not registered.")

        try:
            validated = spec.input_model.model_validate(arguments or {})
        except PydanticValidationError as exc:
            details = "; ".join(
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}" for err in exc.errors()
            )
            return error_dict(
                "invalid_tool_arguments",
                f"Invalid arguments for '{name}': {details}",
            )

        try:
            return spec.handler(self, validated)
        except TwiggyGenieError as exc:
            return error_dict(exc.code, redact_secrets(exc.message))
        except Exception as exc:
            logger.error(
                "Unexpected MCP tool error in %s: %s",
                name,
                redact_secrets(str(exc)),
                exc_info=True,
            )
            return error_dict(
                "internal_tool_error",
                "Tool execution failed due to an internal error.",
            )

    # --- 1. search_restaurants ---
    def search_restaurants(self, params: SearchRestaurantsInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            items_with_dist, total, ref_lat, ref_lng = RestaurantService(
                session
            ).list_restaurants_nearby(
                city=params.city,
                cuisine=params.cuisine,
                is_open=params.is_open,
                price_band=params.price_band,
                min_rating=params.min_rating,
                query=params.query,
                lat=params.lat,
                lng=params.lng,
                radius_km=params.radius_km,
                limit=params.limit,
                offset=params.offset,
            )
            serialized: list[RestaurantRead] = []
            for r, dist in items_with_dist:
                dto = RestaurantRead.model_validate(r)
                dto.distance_km = dist
                serialized.append(dto)
            effective_radius = (
                params.radius_km
                if ref_lat is not None and params.radius_km is not None
                else (10.0 if ref_lat is not None else None)
            )
            payload = SearchRestaurantsOutput(
                items=serialized,
                total=total,
                untrusted_data_notice=UNTRUSTED_RESTAURANT_DATA_NOTICE,
                radius_km=effective_radius,
                reference_lat=ref_lat,
                reference_lng=ref_lng,
            )
            return payload.model_dump(mode="json")

    # --- 2. get_restaurant_details ---
    def get_restaurant_details(self, params: GetRestaurantDetailsInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            svc = RestaurantService(session)
            restaurant = svc.get_restaurant_details(params.restaurant_id)
            view = svc.get_untrusted_restaurant_view(params.restaurant_id)
            detail = RestaurantDetailResponse(
                **RestaurantRead.model_validate(restaurant).model_dump(),
                wrapped_description=view.wrapped_description,
                untrusted_data_notice=view.untrusted_data_notice,
            )
            return GetRestaurantDetailsOutput(restaurant=detail).model_dump(mode="json")

    # --- 3. get_menu ---
    def get_menu(self, params: GetMenuInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            res = DishService(session).get_menu(
                params.restaurant_id,
                diet_type=diet_type,
                excluded_allergens=allergens,
                only_available=params.only_available,
                sort_by=params.sort_by,
            )
            return GetMenuOutput(
                restaurant_id=params.restaurant_id.strip(),
                items=[DishRead.model_validate(d) for d in res.items],
                total=res.total,
                rejected_count=res.rejected_count,
                safety_disclaimer=res.safety_disclaimer,
            ).model_dump(mode="json")

    # --- 4. search_dishes ---
    def search_dishes(self, params: SearchDishesInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            res = DishService(session).search_dishes(
                restaurant_id=params.restaurant_id,
                city=params.city,
                lat=params.lat,
                lng=params.lng,
                radius_km=params.radius_km,
                only_open_restaurants=params.only_open_restaurants,
                veg_type=params.veg_type,
                jain_friendly=params.jain_friendly,
                diet_type=diet_type,
                excluded_allergens=allergens,
                min_spice_level=params.min_spice_level,
                max_spice_level=params.max_spice_level,
                max_price=params.max_price,
                max_prep_minutes=params.max_prep_minutes,
                query=params.query,
                sort_by=params.sort_by,
                limit=params.limit,
                offset=params.offset,
            )
            serialized: list[DishRead] = []
            for d in res.items:
                dto = DishRead.model_validate(d)
                dto.distance_km = res.distances.get(d.id)
                serialized.append(dto)
            return SearchDishesOutput(
                items=serialized,
                total=res.total,
                rejected_count=res.rejected_count,
                safety_disclaimer=res.safety_disclaimer,
                radius_km=res.radius_km,
                reference_lat=res.reference_lat,
                reference_lng=res.reference_lng,
                location_filter_mode=res.location_filter_mode,
            ).model_dump(mode="json")

    # --- 5. check_dietary_constraints ---
    def check_dietary_constraints(self, params: CheckDietaryConstraintsInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            dish = DishService(session).get_dish(params.dish_id)
            res = SafetyService().check_dietary_constraints(dish, params.diet_type)
            return SafetyCheckOutput(
                dish_id=res.dish_id,
                dish_name=res.dish_name,
                allowed=res.allowed,
                diet_ok=res.diet_ok,
                allergen_ok=res.allergen_ok,
                violations=res.violations,
                conflicting_allergens=res.conflicting_allergens,
                declared_allergens=res.declared_allergens,
                metadata_incomplete=res.metadata_incomplete,
                disclaimer=res.disclaimer,
            ).model_dump(mode="json")

    # --- 6. check_allergens ---
    def check_allergens(self, params: CheckAllergensInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            dish = DishService(session).get_dish(params.dish_id)
            _, merged = _effective_safety(
                session,
                self.context,
                requested_diet=None,
                requested_allergens=params.excluded_allergens,
            )
            res = SafetyService().check_allergens(dish, merged)
            return SafetyCheckOutput(
                dish_id=res.dish_id,
                dish_name=res.dish_name,
                allowed=res.allowed,
                diet_ok=res.diet_ok,
                allergen_ok=res.allergen_ok,
                violations=res.violations,
                conflicting_allergens=res.conflicting_allergens,
                declared_allergens=res.declared_allergens,
                metadata_incomplete=res.metadata_incomplete,
                disclaimer=res.disclaimer,
            ).model_dump(mode="json")

    # --- 7. add_to_cart ---
    def add_to_cart(self, params: AddToCartInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            budget = params.budget_limit or self.context.default_budget_limit
            cart_svc = CartService(session)
            cart = cart_svc.add_item(
                self.context.session_key,
                params.dish_id,
                params.quantity,
                user_id=self.context.user_id,
                diet_type=diet_type,
                excluded_allergens=allergens,
                budget_limit=budget,
            )
            summary = _cart_summary_dict(
                cart_svc,
                cart,
                diet_type=diet_type,
                excluded_allergens=allergens,
            )
            return CartToolOutput(summary=summary).model_dump(mode="json")

    # --- 8. update_cart ---
    def update_cart(self, params: UpdateCartInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            budget = params.budget_limit or self.context.default_budget_limit
            cart_svc = CartService(session)
            cart = cart_svc.update_item(
                self.context.session_key,
                params.dish_id,
                params.quantity,
                diet_type=diet_type,
                excluded_allergens=allergens,
                budget_limit=budget,
            )
            summary = _cart_summary_dict(
                cart_svc,
                cart,
                diet_type=diet_type,
                excluded_allergens=allergens,
            )
            return CartToolOutput(summary=summary).model_dump(mode="json")

    # --- 9. remove_from_cart ---
    def remove_from_cart(self, params: RemoveFromCartInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=None,
                requested_allergens=None,
            )
            cart_svc = CartService(session)
            cart = cart_svc.remove_item(self.context.session_key, params.dish_id)
            summary = _cart_summary_dict(
                cart_svc,
                cart,
                diet_type=diet_type,
                excluded_allergens=allergens,
            )
            return CartToolOutput(summary=summary).model_dump(mode="json")

    # --- 10. get_cart ---
    def get_cart(self, params: GetCartInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            cart_svc = CartService(session)
            cart = cart_svc.get_cart(self.context.session_key, user_id=self.context.user_id)
            summary = _cart_summary_dict(
                cart_svc,
                cart,
                diet_type=diet_type,
                excluded_allergens=allergens,
            )
            return CartToolOutput(summary=summary).model_dump(mode="json")

    # --- 11. calculate_delivery_eta ---
    def calculate_delivery_eta(self, params: CalculateDeliveryETAInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            restaurant = RestaurantService(session).get_restaurant_details(params.restaurant_id)
            dish_svc = DishService(session)
            prep_times = [dish_svc.get_dish(did).prep_minutes for did in params.dish_ids]
            eta = ETAService().calculate_delivery_eta(
                restaurant,
                prep_times,
                params.dest_lat,
                params.dest_lng,
            )
            return CalculateDeliveryETAOutput(
                restaurant_id=restaurant.id,
                eta=ETAEstimateRead(
                    prep_minutes=eta.prep_minutes,
                    travel_minutes=eta.travel_minutes,
                    total_eta_minutes=eta.total_eta_minutes,
                    distance_km=eta.distance_km,
                    is_provisional=eta.is_provisional,
                    provider_name=eta.provider_name,
                    estimate_label=eta.estimate_label,
                    disclaimer=eta.disclaimer,
                ),
            ).model_dump(mode="json")

    # --- 12. preview_order ---
    def preview_order(self, params: PreviewOrderInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            budget = params.budget_limit or self.context.default_budget_limit
            res = OrderService(session).preview_order(
                self.context.session_key,
                delivery_address=params.delivery_address,
                delivery_lat=params.delivery_lat,
                delivery_lng=params.delivery_lng,
                user_id=self.context.user_id,
                diet_type=diet_type,
                excluded_allergens=allergens,
                budget_limit=budget,
            )
            preview = OrderPreviewResponse(
                order=OrderRead.model_validate(res.order),
                confirmation_token=res.confirmation_token,
                eta=ETAEstimateRead(
                    prep_minutes=res.eta.prep_minutes,
                    travel_minutes=res.eta.travel_minutes,
                    total_eta_minutes=res.eta.total_eta_minutes,
                    distance_km=res.eta.distance_km,
                    is_provisional=res.eta.is_provisional,
                    provider_name=res.eta.provider_name,
                    estimate_label=res.eta.estimate_label,
                    disclaimer=res.eta.disclaimer,
                ),
                requires_high_value_confirmation=res.requires_high_value_confirmation,
                high_value_threshold=res.high_value_threshold,
                safety_disclaimer=res.safety_disclaimer,
            )
            return PreviewOrderOutput(preview=preview).model_dump(mode="json")

    # --- 13. confirm_order ---
    def confirm_order(self, params: ConfirmOrderInput) -> dict[str, Any]:
        with self.context.managed_session(commit=True) as session:
            diet_type, allergens = _effective_safety(
                session,
                self.context,
                requested_diet=params.diet_type,
                requested_allergens=params.excluded_allergens,
            )
            budget = params.budget_limit or self.context.default_budget_limit
            res = OrderService(session).confirm_order(
                order_id=params.order_id,
                confirmation_token=params.confirmation_token,
                idempotency_key=params.idempotency_key,
                user_confirmed=params.user_confirmed,
                high_value_confirmed=params.high_value_confirmed,
                user_id=self.context.user_id,
                session_key=self.context.session_key,
                delivery_address=params.delivery_address,
                diet_type=diet_type,
                excluded_allergens=allergens,
                budget_limit=budget,
            )
            return ConfirmOrderOutput(
                order=OrderRead.model_validate(res.order),
                replayed=res.replayed,
            ).model_dump(mode="json")

    # --- 14. get_order_status ---
    def get_order_status(self, params: GetOrderStatusInput) -> dict[str, Any]:
        with self.context.managed_session() as session:
            order = OrderService(session).get_order_status(params.order_id)
            if order.user_id is not None and (
                self.context.user_id is None or order.user_id != self.context.user_id
            ):
                raise NotFoundError(f"Order '{params.order_id}' was not found.")
            return GetOrderStatusOutput(order=OrderRead.model_validate(order)).model_dump(
                mode="json"
            )


def _h(fn: Callable[[TwiggyMCPExecutor, Any], dict[str, Any]]) -> Callable[
    [TwiggyMCPExecutor, BaseModel], dict[str, Any]
]:
    return fn


_TOOL_SPECS: dict[str, ToolSpec] = {
    "search_restaurants": ToolSpec(
        name="search_restaurants",
        description="Search restaurants by city, cuisine, open status, rating, or price band.",
        input_model=SearchRestaurantsInput,
        handler=_h(TwiggyMCPExecutor.search_restaurants),
    ),
    "get_restaurant_details": ToolSpec(
        name="get_restaurant_details",
        description=(
            "Fetch restaurant details with its description sandboxed as untrusted merchant data."
        ),
        input_model=GetRestaurantDetailsInput,
        handler=_h(TwiggyMCPExecutor.get_restaurant_details),
    ),
    "get_menu": ToolSpec(
        name="get_menu",
        description="Retrieve a restaurant's menu with deterministic diet and allergen filtering.",
        input_model=GetMenuInput,
        handler=_h(TwiggyMCPExecutor.get_menu),
    ),
    "search_dishes": ToolSpec(
        name="search_dishes",
        description="Search dishes across open restaurants with safety, spice, and price filters.",
        input_model=SearchDishesInput,
        handler=_h(TwiggyMCPExecutor.search_dishes),
    ),
    "check_dietary_constraints": ToolSpec(
        name="check_dietary_constraints",
        description="Authoritatively validate a dish against veg, egg, Jain, or nonveg rules.",
        input_model=CheckDietaryConstraintsInput,
        handler=_h(TwiggyMCPExecutor.check_dietary_constraints),
    ),
    "check_allergens": ToolSpec(
        name="check_allergens",
        description="Authoritatively check a dish's declared allergens against user exclusions.",
        input_model=CheckAllergensInput,
        handler=_h(TwiggyMCPExecutor.check_allergens),
    ),
    "add_to_cart": ToolSpec(
        name="add_to_cart",
        description="Add a dish to the session cart enforcing open status and safety checks.",
        input_model=AddToCartInput,
        handler=_h(TwiggyMCPExecutor.add_to_cart),
    ),
    "update_cart": ToolSpec(
        name="update_cart",
        description="Update quantity of a dish in the session cart with full revalidation.",
        input_model=UpdateCartInput,
        handler=_h(TwiggyMCPExecutor.update_cart),
    ),
    "remove_from_cart": ToolSpec(
        name="remove_from_cart",
        description="Remove a dish from the session cart.",
        input_model=RemoveFromCartInput,
        handler=_h(TwiggyMCPExecutor.remove_from_cart),
    ),
    "get_cart": ToolSpec(
        name="get_cart",
        description="Retrieve and revalidate the current session cart.",
        input_model=GetCartInput,
        handler=_h(TwiggyMCPExecutor.get_cart),
    ),
    "calculate_delivery_eta": ToolSpec(
        name="calculate_delivery_eta",
        description="Calculate a clearly labelled provisional delivery ETA.",
        input_model=CalculateDeliveryETAInput,
        handler=_h(TwiggyMCPExecutor.calculate_delivery_eta),
    ),
    "preview_order": ToolSpec(
        name="preview_order",
        description="Create a pending_confirmation preview with a single-use token (never orders).",
        input_model=PreviewOrderInput,
        handler=_h(TwiggyMCPExecutor.preview_order),
    ),
    "confirm_order": ToolSpec(
        name="confirm_order",
        description=(
            "Confirm a previewed order. Requires explicit user confirmation, token, "
            "idempotency key, and high_value_confirmed=true above INR 2,000."
        ),
        input_model=ConfirmOrderInput,
        handler=_h(TwiggyMCPExecutor.confirm_order),
    ),
    "get_order_status": ToolSpec(
        name="get_order_status",
        description="Fetch order status and line items for an authorized order.",
        input_model=GetOrderStatusInput,
        handler=_h(TwiggyMCPExecutor.get_order_status),
    ),
}


def _strip_schema_noise(node: Any) -> Any:
    if isinstance(node, dict):
        return {
            k: _strip_schema_noise(v)
            for k, v in node.items()
            if k not in ("title", "$defs")
        }
    if isinstance(node, list):
        return [_strip_schema_noise(item) for item in node]
    return node


def export_tool_schemas(*, tool_names: Sequence[str] | None = None) -> list[dict[str, Any]]:
    """Export compact live JSON input schemas directly from the registered MCP ToolSpecs."""
    names = tool_names if tool_names is not None else TOOL_NAMES
    exported: list[dict[str, Any]] = []
    for name in names:
        spec = _TOOL_SPECS.get(name)
        if spec is None:
            continue
        raw_schema = spec.input_model.model_json_schema()
        exported.append(
            {
                "name": spec.name,
                "description": spec.description,
                "parameters": _strip_schema_noise(raw_schema),
            }
        )
    return exported
