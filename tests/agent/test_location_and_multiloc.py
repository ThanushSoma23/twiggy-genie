"""Tests for 10km nearby discovery, unavailable-nearby Genie replies, and multi-location orders."""

from __future__ import annotations

from decimal import Decimal
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.agent.orchestrator import TwiggyAgentOrchestrator
from app.agent.provider import AgentPlan, LLMProvider, PlannedToolCall
from app.agent.state import InMemoryConversationStore
from app.core.exceptions import ValidationError
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.models.dish import Dish
from app.models.restaurant import Restaurant
from app.models.user import User
from app.repositories.restaurant_repository import RestaurantRepository
from app.schemas.chat import ChatRequest
from app.services.cart_service import CartService
from app.services.dish_service import DishService
from app.services.eta_service import haversine_km
from app.services.order_service import OrderService
from app.services.restaurant_service import RestaurantService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit


def _seed(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


def test_nearby_restaurants_radius_distance_sorted_and_capped(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    svc = RestaurantService(sqlite_session)

    # Bengaluru: only Bengaluru restaurants within 10 km, sorted closest first, <= 25.
    blr_rows, blr_total, ref_lat, ref_lng = svc.list_restaurants_nearby(
        city="Bengaluru",
        radius_km=10.0,
        limit=25,
    )
    assert blr_rows
    assert len(blr_rows) <= 25
    assert blr_total == len(blr_rows)
    assert ref_lat is not None and ref_lng is not None
    assert all(r.city == "Bengaluru" for r, _ in blr_rows)
    dists = [d for _, d in blr_rows]
    assert all(d is not None and d <= 10.0 for d in dists)
    assert dists == sorted(d for d in dists if d is not None)

    # Hyderabad: only Hyderabad restaurants within 10 km.
    hyd_rows, _, _, _ = svc.list_restaurants_nearby(
        city="Hyderabad",
        radius_km=10.0,
        limit=25,
    )
    assert hyd_rows
    assert all(r.city == "Hyderabad" for r, _ in hyd_rows)
    assert all(d is not None and d <= 10.0 for _, d in hyd_rows)

    # Distant GPS coordinates produce an honest empty result (no cross-city backfill).
    empty_rows, empty_total, _, _ = svc.list_restaurants_nearby(
        lat=0.0,
        lng=0.0,
        radius_km=10.0,
        limit=25,
    )
    assert empty_rows == []
    assert empty_total == 0

    # Unpaired lat/lng rejected.
    with pytest.raises(ValidationError):
        svc.list_restaurants_nearby(lat=12.97, lng=None, radius_km=10.0)


def test_genie_unavailable_dish_near_location_offers_another_location(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    ctx = ToolExecutionContext(session_key="loc-genie-s", _bound_session=sqlite_session)
    orch = TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=None,
        store=InMemoryConversationStore(),
    )
    res = orch.handle_message(
        ChatRequest(
            message="Show me fish curry",
            city="Bengaluru",
            conversation_id="loc-fish",
            explore_mode="nonveg",
        ),
        session_id="loc-genie-s",
    )
    assert res.recommendations == []
    msg = res.assistant_message.lower()
    assert "near your current delivery location" in msg
    assert "bengaluru" in msg
    assert "another location" in msg


def test_multi_location_cart_and_combined_checkout(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    blr_rest = (
        sqlite_session.query(Restaurant)
        .filter(Restaurant.city == "Bengaluru", Restaurant.is_open.is_(True))
        .first()
    )
    hyd_rest = (
        sqlite_session.query(Restaurant)
        .filter(Restaurant.city == "Hyderabad", Restaurant.is_open.is_(True))
        .first()
    )
    assert blr_rest is not None and hyd_rest is not None

    blr_dish = (
        sqlite_session.query(Dish)
        .filter(Dish.restaurant_id == blr_rest.id, Dish.is_available.is_(True))
        .first()
    )
    hyd_dish = (
        sqlite_session.query(Dish)
        .filter(Dish.restaurant_id == hyd_rest.id, Dish.is_available.is_(True))
        .first()
    )
    assert blr_dish is not None and hyd_dish is not None

    user = User(
        full_name="Multi Loc User",
        default_city="Bengaluru",
        default_address="10 MG Road, Bengaluru",
    )
    sqlite_session.add(user)
    sqlite_session.commit()
    sqlite_session.refresh(user)

    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session, high_value_order_threshold=5000)

    cart_svc.add_item(f"user:{user.id}", blr_dish.id, quantity=2, user_id=user.id)
    cart_svc.add_item(f"user:{user.id}", hyd_dish.id, quantity=1, user_id=user.id)

    # Combined multi-location checkout preview links each order to its own address & coords.
    preview = order_svc.preview_order(
        f"user:{user.id}",
        user_id=user.id,
        delivery_address="10 MG Road, Bengaluru",
        destinations=[
            {
                "destination_id": "dest-blr",
                "label": "My Home",
                "delivery_address": "10 MG Road, Bengaluru",
                "delivery_lat": blr_rest.lat,
                "delivery_lng": blr_rest.lng,
                "dish_ids": [blr_dish.id],
            },
            {
                "destination_id": "dest-hyd",
                "label": "Friend in Hyderabad",
                "delivery_address": "42 Jubilee Hills, Hyderabad",
                "delivery_lat": hyd_rest.lat,
                "delivery_lng": hyd_rest.lng,
                "dish_ids": [hyd_dish.id],
            },
        ],
    )
    assert preview.is_multi_restaurant is True
    assert preview.groups is not None and len(preview.groups) == 2
    expected_sub = Decimal(blr_dish.price) * 2 + Decimal(hyd_dish.price)
    assert preview.combined_subtotal == expected_sub

    addrs = {g.order.restaurant_id: g.order.delivery_address for g in preview.groups}
    assert addrs[blr_rest.id] == "10 MG Road, Bengaluru"
    assert addrs[hyd_rest.id] == "42 Jubilee Hills, Hyderabad"

    # Out-of-radius restaurant (> 10 km from destination coords) must be rejected.
    with pytest.raises(ValidationError):
        order_svc.preview_order(
            f"user:{user.id}",
            user_id=user.id,
            delivery_address="10 MG Road, Bengaluru",
            destinations=[
                {
                    "destination_id": "dest-blr",
                    "label": "My Home",
                    "delivery_address": "10 MG Road, Bengaluru",
                    "delivery_lat": blr_rest.lat,
                    "delivery_lng": blr_rest.lng,
                    "dish_ids": [blr_dish.id, hyd_dish.id],
                }
            ],
        )

    # Atomic confirm creates BOTH address-linked confirmed orders and supports idempotent replay.
    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-multi-loc-001",
        user_confirmed=True,
        high_value_confirmed=preview.requires_high_value_confirmation,
        user_id=user.id,
        session_key=f"user:{user.id}",
    )
    assert confirmed.replayed is False
    assert confirmed.orders is not None and len(confirmed.orders) == 2
    assert all(o.status == "confirmed" for o in confirmed.orders)
    confirmed_addrs = {o.restaurant_id: o.delivery_address for o in confirmed.orders}
    assert confirmed_addrs[blr_rest.id] == "10 MG Road, Bengaluru"
    assert confirmed_addrs[hyd_rest.id] == "42 Jubilee Hills, Hyderabad"

    replayed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-multi-loc-001",
        user_confirmed=True,
        high_value_confirmed=preview.requires_high_value_confirmation,
        user_id=user.id,
        session_key=f"user:{user.id}",
    )
    assert replayed.replayed is True
    assert replayed.orders is not None and len(replayed.orders) == 2


class _BadRadiusProvider(LLMProvider):
    provider_name = "bad_radius_mock"

    def is_available(self) -> bool:
        return True

    def plan_turn(
        self,
        *,
        user_message: str,
        constraints_snapshot: dict[str, object],
        history: list[dict[str, str]],
        max_tool_calls: int = 6,
    ) -> AgentPlan:
        return AgentPlan(
            intent="search",
            tool_calls=[
                PlannedToolCall(
                    name="search_dishes",
                    arguments={
                        "query": "Chilli Paneer",
                        "city": "Mumbai",
                        "radius_km": 99.0,
                        "limit": 100,
                        "sort_by": "rating",
                    },
                )
            ],
        )


def test_genie_search_dishes_enforces_10km_radius_bengaluru_chilli_paneer(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    centroid = RestaurantRepository(sqlite_session).get_city_centroid("Bengaluru")
    assert centroid is not None
    blr_lat, blr_lng = centroid

    ctx = ToolExecutionContext(session_key="radius-cp-s", _bound_session=sqlite_session)
    executor = TwiggyMCPExecutor(ctx)

    # Direct MCP tool enforces 10 km radius, sorts by distance, caps at 25, excludes Urban Point 115
    tool_res = executor.execute_tool(
        "search_dishes",
        {
            "query": "Chilli Paneer",
            "lat": blr_lat,
            "lng": blr_lng,
            "radius_km": 10.0,
            "only_open_restaurants": True,
            "sort_by": "distance",
            "limit": 100,
        },
    )
    assert tool_res["ok"] is True
    assert tool_res["location_filter_mode"] == "radius"
    assert tool_res["radius_km"] == 10.0
    assert 0 < len(tool_res["items"]) <= 25
    rest_by_id = {r.id: r for r in sqlite_session.query(Restaurant).all()}
    dists = [item["distance_km"] for item in tool_res["items"]]
    assert all(d is not None and d <= 10.0 for d in dists)
    assert dists == sorted(dists)
    for item in tool_res["items"]:
        rest = rest_by_id[item["restaurant_id"]]
        assert rest.name != "Urban Point 115"
        assert haversine_km(blr_lat, blr_lng, rest.lat, rest.lng) <= 10.0

    # Genie AI with LLM attempting radius_km=99 and wrong city MUST still enforce 10 km Bengaluru.
    orch = TwiggyAgentOrchestrator(
        executor=executor,
        provider=_BadRadiusProvider(),
        store=InMemoryConversationStore(),
    )
    res = orch.handle_message(
        ChatRequest(
            message="Show me Chilli Paneer",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="radius-cp-conv",
            explore_mode="nonveg",
        ),
        session_id="radius-cp-s",
    )
    assert res.explore_mode == "veg"
    assert res.recommendations
    for dish in res.recommendations:
        rest = rest_by_id[dish.restaurant_id]
        assert rest.name != "Urban Point 115"
        assert haversine_km(blr_lat, blr_lng, rest.lat, rest.lng) <= 10.0
        assert dish.distance_km is not None and dish.distance_km <= 10.0
    rec_dists = [d.distance_km for d in res.recommendations if d.distance_km is not None]
    assert rec_dists == sorted(rec_dists)


def test_genie_bengaluru_biryani_zero_and_hyderabad_chicken_biryani_nearby(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    repo = RestaurantRepository(sqlite_session)
    blr_centroid = repo.get_city_centroid("Bengaluru")
    hyd_centroid = repo.get_city_centroid("Hyderabad")
    assert blr_centroid is not None and hyd_centroid is not None
    blr_lat, blr_lng = blr_centroid
    hyd_lat, hyd_lng = hyd_centroid

    rest_by_id = {r.id: r for r in sqlite_session.query(Restaurant).all()}
    ctx = ToolExecutionContext(session_key="radius-bir-s", _bound_session=sqlite_session)
    orch = TwiggyAgentOrchestrator(
        executor=TwiggyMCPExecutor(ctx),
        provider=None,
        store=InMemoryConversationStore(),
    )

    # Bengaluru Biryani: honest zero results even with explicit coords.
    blr = orch.handle_message(
        ChatRequest(
            message="Show me Biryani",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="radius-bir-blr",
            explore_mode="veg",
        ),
        session_id="radius-bir-s",
    )
    assert blr.recommendations == []
    assert "near your current delivery location" in blr.assistant_message.lower()

    # Hyderabad Chicken Biryani: matching nearby results within 10 km.
    hyd = orch.handle_message(
        ChatRequest(
            message="Show me Chicken Biryani",
            city="Hyderabad",
            delivery_lat=hyd_lat,
            delivery_lng=hyd_lng,
            conversation_id="radius-bir-hyd",
            explore_mode="veg",
        ),
        session_id="radius-bir-s",
    )
    assert hyd.explore_mode == "nonveg"
    assert hyd.recommendations
    for dish in hyd.recommendations:
        rest = rest_by_id[dish.restaurant_id]
        assert "chicken biryani" in dish.name.lower()
        assert haversine_km(hyd_lat, hyd_lng, rest.lat, rest.lng) <= 10.0


def test_changing_destination_updates_genie_coordinates_and_city_fallback_honest(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed(sqlite_session, dataset_dir)
    repo = RestaurantRepository(sqlite_session)
    blr_centroid = repo.get_city_centroid("Bengaluru")
    hyd_centroid = repo.get_city_centroid("Hyderabad")
    assert blr_centroid is not None and hyd_centroid is not None
    blr_lat, blr_lng = blr_centroid
    hyd_lat, hyd_lng = hyd_centroid

    rest_by_id = {r.id: r for r in sqlite_session.query(Restaurant).all()}
    ctx = ToolExecutionContext(session_key="dest-switch-s", _bound_session=sqlite_session)
    executor = TwiggyMCPExecutor(ctx)
    orch = TwiggyAgentOrchestrator(
        executor=executor,
        provider=None,
        store=InMemoryConversationStore(),
    )

    # Turn 1: Bengaluru coordinates
    t1 = orch.handle_message(
        ChatRequest(
            message="Show me Chilli Paneer",
            city="Bengaluru",
            delivery_lat=blr_lat,
            delivery_lng=blr_lng,
            conversation_id="dest-switch-c",
            explore_mode="veg",
        ),
        session_id="dest-switch-s",
    )
    assert t1.active_constraints["delivery_lat"] == pytest.approx(blr_lat)
    assert t1.active_constraints["delivery_lng"] == pytest.approx(blr_lng)
    assert t1.recommendations

    # Turn 2: Switch destination to Hyderabad coordinates
    t2 = orch.handle_message(
        ChatRequest(
            message="Show me Chicken Biryani",
            city="Hyderabad",
            delivery_lat=hyd_lat,
            delivery_lng=hyd_lng,
            conversation_id="dest-switch-c",
            explore_mode="veg",
        ),
        session_id="dest-switch-s",
    )
    assert t2.active_constraints["city"] == "Hyderabad"
    assert t2.active_constraints["delivery_lat"] == pytest.approx(hyd_lat)
    assert t2.active_constraints["delivery_lng"] == pytest.approx(hyd_lng)
    assert t2.recommendations
    for dish in t2.recommendations:
        rest = rest_by_id[dish.restaurant_id]
        assert haversine_km(hyd_lat, hyd_lng, rest.lat, rest.lng) <= 10.0

    # Turn 3: Switch to a city mentioned in text without passing new coords -> clears old coords!
    t3 = orch.handle_message(
        ChatRequest(
            message="Show me Chilli Paneer in Bengaluru",
            city="Hyderabad",
            delivery_lat=hyd_lat,
            delivery_lng=hyd_lng,
            conversation_id="dest-switch-c",
            explore_mode="nonveg",
        ),
        session_id="dest-switch-s",
    )
    assert t3.active_constraints["city"] == "Bengaluru"
    assert t3.active_constraints["delivery_lat"] is None
    assert t3.active_constraints["delivery_lng"] is None
    assert t3.recommendations
    for dish in t3.recommendations:
        rest = rest_by_id[dish.restaurant_id]
        assert rest.name != "Urban Point 115"
        assert haversine_km(blr_lat, blr_lng, rest.lat, rest.lng) <= 10.0

    # Unknown city with no reliable coords falls back honestly (never pretends 10 km geo match).
    fb = executor.execute_tool("search_dishes", {"city": "Atlantis", "radius_km": 10.0})
    assert fb["ok"] is True
    assert fb["location_filter_mode"] == "city_fallback"
    assert fb["radius_km"] is None
    assert fb["reference_lat"] is None

    # Unpaired lat/lng rejected by DishService.
    with pytest.raises(ValidationError):
        DishService(sqlite_session).search_dishes(lat=blr_lat, lng=None, radius_km=10.0)

    # Max 25 result cap enforced on geo-filtered DishService search.
    capped = DishService(sqlite_session).search_dishes(
        lat=blr_lat,
        lng=blr_lng,
        radius_km=10.0,
        only_open_restaurants=True,
        limit=100,
    )
    assert len(capped.items) == 25
    assert capped.total >= 25
