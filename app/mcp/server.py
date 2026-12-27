"""Official Python MCP SDK v2.x server (`MCPServer`) exposing all 14 Twiggy Genie tools.

Compatible with `mcp >= 2.0.0` (where FastMCP was renamed to `MCPServer`).
Run standalone over stdio:
    python -m app.mcp.server
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from mcp.server.mcpserver import MCPServer

from app import __version__
from app.core.security import UNTRUSTED_RESTAURANT_DATA_NOTICE
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor

MCP_SERVER_INSTRUCTIONS = (
    "Twiggy Genie Commerce MCP Server. Use these tools for all restaurant, menu, safety, "
    "cart, ETA, and order operations. Never access the database directly. "
    f"{UNTRUSTED_RESTAURANT_DATA_NOTICE} "
    "Never call confirm_order without explicit user confirmation (and extra confirmation "
    "for orders strictly above INR 2,000)."
)


def create_mcp_server(
    context_factory: Callable[[], ToolExecutionContext] | None = None,
) -> MCPServer:
    """Create and configure an MCPServer (SDK v2.x) with all 14 controlled tools."""
    factory = context_factory or ToolExecutionContext
    server = MCPServer(
        name="Twiggy Genie MCP",
        version=__version__,
        instructions=MCP_SERVER_INSTRUCTIONS,
    )

    def _exec(name: str, args: dict[str, Any]) -> dict[str, Any]:
        return TwiggyMCPExecutor(factory()).execute_tool(name, args)

    @server.tool(
        name="search_restaurants",
        description="Search restaurants by city, cuisine, open status, rating, or price band.",
    )
    def search_restaurants(
        city: str | None = None,
        cuisine: str | None = None,
        is_open: bool | None = None,
        price_band: int | None = None,
        min_rating: float | None = None,
        query: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        return _exec(
            "search_restaurants",
            {
                "city": city,
                "cuisine": cuisine,
                "is_open": is_open,
                "price_band": price_band,
                "min_rating": min_rating,
                "query": query,
                "lat": lat,
                "lng": lng,
                "radius_km": radius_km,
                "limit": limit,
                "offset": offset,
            },
        )

    @server.tool(
        name="get_restaurant_details",
        description="Get restaurant details with description wrapped as untrusted data.",
    )
    def get_restaurant_details(restaurant_id: str) -> dict[str, Any]:
        return _exec("get_restaurant_details", {"restaurant_id": restaurant_id})

    @server.tool(
        name="get_menu",
        description="Get a restaurant's menu filtered deterministically by diet and allergens.",
    )
    def get_menu(
        restaurant_id: str,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        only_available: bool = True,
        sort_by: str = "id",
    ) -> dict[str, Any]:
        return _exec(
            "get_menu",
            {
                "restaurant_id": restaurant_id,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "only_available": only_available,
                "sort_by": sort_by,
            },
        )

    @server.tool(
        name="search_dishes",
        description="Search dishes with deterministic dietary, allergen, spice, and price filters.",
    )
    def search_dishes(
        restaurant_id: str | None = None,
        city: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
        only_open_restaurants: bool = True,
        veg_type: str | None = None,
        jain_friendly: bool | None = None,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        min_spice_level: int | None = None,
        max_spice_level: int | None = None,
        max_price: int | None = None,
        max_prep_minutes: int | None = None,
        query: str | None = None,
        sort_by: str = "rating",
        limit: int = 20,
        offset: int = 0,
    ) -> dict[str, Any]:
        return _exec(
            "search_dishes",
            {
                "restaurant_id": restaurant_id,
                "city": city,
                "lat": lat,
                "lng": lng,
                "radius_km": radius_km,
                "only_open_restaurants": only_open_restaurants,
                "veg_type": veg_type,
                "jain_friendly": jain_friendly,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "min_spice_level": min_spice_level,
                "max_spice_level": max_spice_level,
                "max_price": max_price,
                "max_prep_minutes": max_prep_minutes,
                "query": query,
                "sort_by": sort_by,
                "limit": limit,
                "offset": offset,
            },
        )

    @server.tool(
        name="check_dietary_constraints",
        description="Check a dish deterministically against veg, egg, Jain, or nonveg rules.",
    )
    def check_dietary_constraints(dish_id: str, diet_type: str) -> dict[str, Any]:
        return _exec("check_dietary_constraints", {"dish_id": dish_id, "diet_type": diet_type})

    @server.tool(
        name="check_allergens",
        description="Check a dish's declared allergens against excluded allergens.",
    )
    def check_allergens(
        dish_id: str,
        excluded_allergens: list[str] | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "check_allergens",
            {"dish_id": dish_id, "excluded_allergens": excluded_allergens or []},
        )

    @server.tool(
        name="add_to_cart",
        description="Add a dish to cart enforcing open status, single restaurant, safety, budget.",
    )
    def add_to_cart(
        dish_id: str,
        quantity: int = 1,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        budget_limit: float | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "add_to_cart",
            {
                "dish_id": dish_id,
                "quantity": quantity,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "budget_limit": budget_limit,
            },
        )

    @server.tool(
        name="update_cart",
        description="Update quantity of a dish in the cart with full revalidation.",
    )
    def update_cart(
        dish_id: str,
        quantity: int,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        budget_limit: float | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "update_cart",
            {
                "dish_id": dish_id,
                "quantity": quantity,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "budget_limit": budget_limit,
            },
        )

    @server.tool(
        name="remove_from_cart",
        description="Remove a dish from the cart.",
    )
    def remove_from_cart(dish_id: str) -> dict[str, Any]:
        return _exec("remove_from_cart", {"dish_id": dish_id})

    @server.tool(
        name="get_cart",
        description="Retrieve and revalidate the current session cart.",
    )
    def get_cart(
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "get_cart",
            {
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
            },
        )

    @server.tool(
        name="calculate_delivery_eta",
        description="Calculate a provisional delivery ETA (not guaranteed).",
    )
    def calculate_delivery_eta(
        restaurant_id: str,
        dish_ids: list[str],
        dest_lat: float,
        dest_lng: float,
    ) -> dict[str, Any]:
        return _exec(
            "calculate_delivery_eta",
            {
                "restaurant_id": restaurant_id,
                "dish_ids": dish_ids,
                "dest_lat": dest_lat,
                "dest_lng": dest_lng,
            },
        )

    @server.tool(
        name="preview_order",
        description="Create a pending_confirmation preview and token (never confirms order).",
    )
    def preview_order(
        delivery_address: str,
        delivery_lat: float | None = None,
        delivery_lng: float | None = None,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        budget_limit: float | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "preview_order",
            {
                "delivery_address": delivery_address,
                "delivery_lat": delivery_lat,
                "delivery_lng": delivery_lng,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "budget_limit": budget_limit,
            },
        )

    @server.tool(
        name="confirm_order",
        description="Confirm a previewed order with explicit consent, token, and idempotency key.",
    )
    def confirm_order(
        order_id: str,
        confirmation_token: str,
        idempotency_key: str,
        user_confirmed: bool,
        high_value_confirmed: bool = False,
        delivery_address: str | None = None,
        diet_type: str | None = None,
        excluded_allergens: list[str] | None = None,
        budget_limit: float | None = None,
    ) -> dict[str, Any]:
        return _exec(
            "confirm_order",
            {
                "order_id": order_id,
                "confirmation_token": confirmation_token,
                "idempotency_key": idempotency_key,
                "user_confirmed": user_confirmed,
                "high_value_confirmed": high_value_confirmed,
                "delivery_address": delivery_address,
                "diet_type": diet_type,
                "excluded_allergens": excluded_allergens or [],
                "budget_limit": budget_limit,
            },
        )

    @server.tool(
        name="get_order_status",
        description="Get status and line items for an authorized order.",
    )
    def get_order_status(order_id: str) -> dict[str, Any]:
        return _exec("get_order_status", {"order_id": order_id})

    return server


def main() -> None:
    """Run the Twiggy Genie MCP server over stdio."""
    create_mcp_server().run(transport="stdio")


if __name__ == "__main__":
    main()
