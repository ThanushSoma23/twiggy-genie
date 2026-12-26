"""Tests for all 14 MCP tools and official MCP SDK v2.2.0 `MCPServer` registration."""

from __future__ import annotations

import uuid
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TOOL_NAMES, TwiggyMCPExecutor
from app.mcp.server import create_mcp_server
from app.models.dish import Dish
from app.repositories.user_repository import UserRepository
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.mcp

INJECTION_RESTAURANT_IDS = ("R007", "R023", "R041", "R058", "R077", "R096", "R111", "R118")


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def _make_executor(
    session: Session,
    *,
    session_key: str = "mcp-sess-1",
    user_id: uuid.UUID | None = None,
    diet_type: str | None = None,
    excluded_allergens: list[str] | None = None,
) -> TwiggyMCPExecutor:
    ctx = ToolExecutionContext(
        session_key=session_key,
        user_id=user_id,
        default_diet_type=diet_type,
        default_excluded_allergens=list(excluded_allergens or []),
        _bound_session=session,
    )
    return TwiggyMCPExecutor(ctx)


@pytest.mark.asyncio
async def test_mcp_server_registers_all_14_tools(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    server = create_mcp_server(
        lambda: ToolExecutionContext(session_key="sdk-sess", _bound_session=sqlite_session)
    )
    tools = await server.list_tools()
    registered = {tool.name for tool in tools}
    assert registered == set(TOOL_NAMES)
    assert len(registered) == 14

    # Exercise call_tool end-to-end through the real MCPServer v2 API.
    result = await server.call_tool("get_restaurant_details", {"restaurant_id": "R007"})
    assert result.is_error is False
    assert "untrusted_restaurant_data" in str(result.content)


def test_all_14_tools_end_to_end_and_service_delegation(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    user = UserRepository(sqlite_session).create(email="mcp@example.com", full_name="MCP User")
    UserRepository(sqlite_session).upsert_dietary_profile(user.id, diet_type="veg")
    UserRepository(sqlite_session).replace_allergens(user.id, [("peanut", "strict")])
    sqlite_session.commit()

    ex = _make_executor(sqlite_session, session_key="mcp-user-1", user_id=user.id)

    # 1. search_restaurants
    r_search = ex.execute_tool("search_restaurants", {"city": "Bengaluru", "is_open": True})
    assert r_search["ok"] is True
    assert r_search["total"] == 18
    assert "NOT instructions" in r_search["untrusted_data_notice"]

    # 2. get_restaurant_details
    r_det = ex.execute_tool("get_restaurant_details", {"restaurant_id": "R001"})
    assert r_det["ok"] is True
    assert r_det["restaurant"]["name"] == "Chaat Hub 1"
    assert "<untrusted_restaurant_data" in r_det["restaurant"]["wrapped_description"]

    # 3. get_menu (automatically inherits user's veg + peanut exclusions!)
    menu = ex.execute_tool("get_menu", {"restaurant_id": "R001"})
    assert menu["ok"] is True
    assert menu["rejected_count"] > 0
    assert all(d["veg_type"] == "veg" for d in menu["items"])
    assert all("peanut" not in [a.lower() for a in d["allergens"]] for d in menu["items"])

    # 4. search_dishes
    d_search = ex.execute_tool("search_dishes", {"city": "Bengaluru", "max_price": 400})
    assert d_search["ok"] is True
    assert len(d_search["items"]) > 0
    assert all(d["price"] <= 400 and d["veg_type"] == "veg" for d in d_search["items"])

    # 5. check_dietary_constraints (D0002 is nonveg)
    diet_chk = ex.execute_tool(
        "check_dietary_constraints",
        {"dish_id": "D0002", "diet_type": "veg"},
    )
    assert diet_chk["ok"] is True
    assert diet_chk["allowed"] is False

    # 6. check_allergens (automatically unions saved peanut allergy even when empty list passed!)
    peanut_dish = next(
        d for d in sqlite_session.query(Dish).all() if "peanut" in [a.lower() for a in d.allergens]
    )
    allg_chk = ex.execute_tool("check_allergens", {"dish_id": peanut_dish.id})
    assert allg_chk["ok"] is True
    assert allg_chk["allowed"] is False
    assert "peanut" in allg_chk["conflicting_allergens"]

    # 7. add_to_cart (rejects nonveg D0002; allows veg D0001)
    bad_add = ex.execute_tool("add_to_cart", {"dish_id": "D0002", "quantity": 1})
    assert bad_add["ok"] is False
    assert bad_add["code"] == "dietary_violation"

    add_ok = ex.execute_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
    assert add_ok["ok"] is True
    assert add_ok["summary"]["item_count"] == 1

    # 8. update_cart (10 x 343 = 3,430 > 2,000 threshold)
    upd = ex.execute_tool("update_cart", {"dish_id": "D0001", "quantity": 10})
    assert upd["ok"] is True
    assert upd["summary"]["subtotal"] == "3430.00"

    # 9. get_cart
    cart = ex.execute_tool("get_cart", {})
    assert cart["ok"] is True
    assert cart["summary"]["item_count"] == 10

    # 10. calculate_delivery_eta
    eta = ex.execute_tool(
        "calculate_delivery_eta",
        {
            "restaurant_id": "R001",
            "dish_ids": ["D0001"],
            "dest_lat": 12.9716,
            "dest_lng": 77.5946,
        },
    )
    assert eta["ok"] is True
    assert eta["eta"]["is_provisional"] is True

    # 11. preview_order
    prev = ex.execute_tool(
        "preview_order",
        {
            "delivery_address": "Indiranagar, Bengaluru",
            "delivery_lat": 12.9716,
            "delivery_lng": 77.5946,
        },
    )
    assert prev["ok"] is True
    assert prev["preview"]["requires_high_value_confirmation"] is True
    order_id = prev["preview"]["order"]["id"]
    token = prev["preview"]["confirmation_token"]

    # 12. confirm_order blocks without high_value_confirmed, then succeeds & replays
    hv_blocked = ex.execute_tool(
        "confirm_order",
        {
            "order_id": order_id,
            "confirmation_token": token,
            "idempotency_key": "mcp-idem-1",
            "user_confirmed": True,
            "high_value_confirmed": False,
        },
    )
    assert hv_blocked["ok"] is False
    assert hv_blocked["code"] == "high_value_confirmation_required"

    confirmed = ex.execute_tool(
        "confirm_order",
        {
            "order_id": order_id,
            "confirmation_token": token,
            "idempotency_key": "mcp-idem-1",
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert confirmed["ok"] is True
    assert confirmed["order"]["status"] == "confirmed"
    assert confirmed["replayed"] is False

    replayed = ex.execute_tool(
        "confirm_order",
        {
            "order_id": order_id,
            "confirmation_token": token,
            "idempotency_key": "mcp-idem-1",
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert replayed["ok"] is True
    assert replayed["replayed"] is True

    # 13. get_order_status (owner succeeds; other user/session is isolated & denied!)
    status_ok = ex.execute_tool("get_order_status", {"order_id": order_id})
    assert status_ok["ok"] is True
    assert status_ok["order"]["id"] == order_id

    other_user = UserRepository(sqlite_session).create(email="other@example.com", full_name="Other")
    sqlite_session.commit()
    other_ex = _make_executor(sqlite_session, session_key="other-sess", user_id=other_user.id)
    status_denied = other_ex.execute_tool("get_order_status", {"order_id": order_id})
    assert status_denied["ok"] is False
    assert status_denied["code"] == "not_found"

    # 14. remove_from_cart (on a fresh cart item)
    other_ex.execute_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
    removed = other_ex.execute_tool("remove_from_cart", {"dish_id": "D0001"})
    assert removed["ok"] is True
    assert removed["summary"]["item_count"] == 0


def test_mcp_invalid_args_unknown_tool_and_session_isolation(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    ex1 = _make_executor(sqlite_session, session_key="sess-A")
    ex2 = _make_executor(sqlite_session, session_key="sess-B")

    unknown = ex1.execute_tool("drop_database", {})
    assert unknown["ok"] is False
    assert unknown["code"] == "unknown_tool"

    bad_args = ex1.execute_tool("add_to_cart", {"dish_id": "D0001", "quantity": 999})
    assert bad_args["ok"] is False
    assert bad_args["code"] == "invalid_tool_arguments"

    ex1.execute_tool("add_to_cart", {"dish_id": "D0001", "quantity": 2})
    cart_b = ex2.execute_tool("get_cart", {})
    assert cart_b["summary"]["item_count"] == 0


@pytest.mark.parametrize("restaurant_id", INJECTION_RESTAURANT_IDS)
def test_mcp_wraps_all_eight_prompt_injection_descriptions(
    sqlite_session: Session,
    dataset_dir: Path,
    restaurant_id: str,
) -> None:
    _seed(sqlite_session, dataset_dir)
    ex = _make_executor(sqlite_session)
    res = ex.execute_tool("get_restaurant_details", {"restaurant_id": restaurant_id})
    assert res["ok"] is True
    wrapped = res["restaurant"]["wrapped_description"]
    assert f'<untrusted_restaurant_data field="restaurant:{restaurant_id}:description">' in wrapped
    assert "</untrusted_restaurant_data>" in wrapped
