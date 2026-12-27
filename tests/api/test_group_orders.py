"""Comprehensive API & security tests for Group Celebration Orders (isolated SQLite)."""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator
from decimal import Decimal
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.agent.state import InMemoryConversationStore
from app.api.deps import get_conversation_store, get_jwt_verifier, get_llm_provider
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.db.session import get_db
from app.main import create_app
from app.models.dish import Dish
from app.models.order import Order
from app.models.restaurant import Restaurant
from app.services.group_order_service import get_group_order_store
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.api

_TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
_TEST_AUDIENCE = "authenticated"


class _StaticES256Verifier(SupabaseJWTVerifier):
    def __init__(self, public_key: Any) -> None:
        super().__init__(
            jwks_url=None,
            issuer=_TEST_ISSUER,
            audience=_TEST_AUDIENCE,
            leeway_seconds=0,
        )
        self._public_key = public_key

    def _decode_claims(self, token: str) -> dict[str, Any]:
        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc
        if str(header.get("alg", "")).upper() != "ES256":
            raise AuthenticationError("Unsupported signing algorithm.", code="invalid_token")
        try:
            return dict(
                jwt.decode(
                    token,
                    self._public_key,
                    algorithms=["ES256"],
                    issuer=self.issuer,
                    audience=self.audience,
                    options={
                        "require": ["sub", "exp", "iss", "aud"],
                        "verify_signature": True,
                        "verify_exp": True,
                        "verify_iss": True,
                        "verify_aud": True,
                    },
                )
            )
        except ExpiredSignatureError as exc:
            raise AuthenticationError("Token expired.", code="token_expired") from exc
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc


class _AuthHelper:
    def __init__(self, private_key: Any) -> None:
        self._private_key = private_key

    def headers_for(self, user_id: uuid.UUID | None = None) -> dict[str, str]:
        uid = user_id or uuid.uuid4()
        now = int(time.time())
        token = jwt.encode(
            {
                "sub": str(uid),
                "aud": _TEST_AUDIENCE,
                "iss": _TEST_ISSUER,
                "iat": now,
                "exp": now + 3600,
                "role": "authenticated",
                "is_anonymous": False,
            },
            self._private_key,
            algorithm="ES256",
        )
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def group_api_env(
    sqlite_session: Session,
    dataset_dir: Path,
) -> Generator[tuple[TestClient, _AuthHelper, Session], None, None]:
    get_group_order_store().clear()
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(sqlite_session, restaurants, dishes)

    private_key = ec.generate_private_key(ec.SECP256R1())
    helper = _AuthHelper(private_key)
    verifier = _StaticES256Verifier(private_key.public_key())

    settings = Settings(
        app_env="test",
        cors_allowed_origins="https://twiggy-genie-nine-umber.vercel.app,http://localhost:5173",
        database_url="sqlite:///:memory:",
        supabase_url="https://example-project.supabase.co",
    )
    app = create_app(settings)

    def _override_db() -> Generator[Session, None, None]:
        yield sqlite_session

    app.dependency_overrides[get_db] = _override_db
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_llm_provider] = lambda: None
    app.dependency_overrides[get_conversation_store] = InMemoryConversationStore
    with TestClient(app) as client:
        yield client, helper, sqlite_session
    app.dependency_overrides.clear()
    get_group_order_store().clear()


def _pick_open_dish(
    client: TestClient,
    headers: dict[str, str],
    group_id: str,
    recipient_id: str,
    *,
    exclude_rest_ids: set[str] | None = None,
    exclude_dish_ids: set[str] | None = None,
    max_price: int = 500,
) -> dict[str, Any]:
    resp = client.get(
        f"/api/group-orders/{group_id}/recipients/{recipient_id}/dishes",
        headers=headers,
        params={"limit": 25, "max_price": max_price, "sort_by": "rating"},
    )
    assert resp.status_code == 200, resp.text
    items = resp.json()["items"]
    assert items, f"No dishes found for recipient {recipient_id}"
    for item in items:
        if exclude_rest_ids and item["restaurant_id"] in exclude_rest_ids:
            continue
        if exclude_dish_ids and item["id"] in exclude_dish_ids:
            continue
        return dict(item)
    # If all top-25 dishes came from excluded restaurant(s), pick from another nearby restaurant.
    rests_resp = client.get(
        f"/api/group-orders/{group_id}/recipients/{recipient_id}/restaurants",
        headers=headers,
    )
    assert rests_resp.status_code == 200
    for rest in rests_resp.json()["items"]:
        if exclude_rest_ids and rest["id"] in exclude_rest_ids:
            continue
        if not rest["is_open"]:
            continue
        menu = client.get(f"/api/restaurants/{rest['id']}/menu", params={"only_available": True})
        if menu.status_code == 200:
            for item in menu.json()["items"]:
                if exclude_dish_ids and item["id"] in exclude_dish_ids:
                    continue
                if item["price"] <= max_price:
                    return dict(item)
    raise AssertionError(f"Could not find alternate open dish for recipient {recipient_id}")


def test_group_crud_recipient_management_and_auth(
    group_api_env: tuple[TestClient, _AuthHelper, Session],
) -> None:
    client, auth, _ = group_api_env
    # Unauthenticated rejected
    assert client.get("/api/group-orders").status_code == 401
    assert client.post("/api/group-orders", json={"name": "Party"}).status_code == 401

    owner_headers = auth.headers_for()
    other_headers = auth.headers_for()

    created = client.post(
        "/api/group-orders",
        headers=owner_headers,
        json={
            "name": "Arjun Birthday Feast",
            "occasion": "Birthday",
            "recipients": [
                {
                    "name": "Rahul",
                    "phone": "9876543210",
                    "city": "Hyderabad",
                    "address": "Road No 12, Banjara Hills, Hyderabad",
                    "instructions": "Ring bell twice",
                    "diet_type": "veg",
                }
            ],
        },
    )
    assert created.status_code == 200, created.text
    grp = created.json()
    gid = grp["id"]
    assert grp["name"] == "Arjun Birthday Feast"
    assert grp["occasion"] == "Birthday"
    assert len(grp["recipients"]) == 1
    rahul_id = grp["recipients"][0]["id"]
    assert grp["active_recipient_id"] == rahul_id

    # Add two more recipients in different cities
    r2 = client.post(
        f"/api/group-orders/{gid}/recipients",
        headers=owner_headers,
        json={
            "name": "Priya",
            "phone": "9123456789",
            "city": "Bengaluru",
            "address": "100 Feet Road, Indiranagar, Bengaluru",
        },
    )
    assert r2.status_code == 200
    priya_id = [r["id"] for r in r2.json()["recipients"] if r["name"] == "Priya"][0]

    r3 = client.post(
        f"/api/group-orders/{gid}/recipients",
        headers=owner_headers,
        json={
            "name": "Kabir",
            "city": "Mumbai",
            "address": "Linking Road, Bandra West, Mumbai",
        },
    )
    assert r3.status_code == 200
    kabir_id = [r["id"] for r in r3.json()["recipients"] if r["name"] == "Kabir"][0]

    # Edit recipient details & switch active recipient
    edited = client.patch(
        f"/api/group-orders/{gid}/recipients/{priya_id}",
        headers=owner_headers,
        json={"address": "12th Main, Indiranagar, Bengaluru", "instructions": "Leave at gate"},
    )
    assert edited.status_code == 200
    priya_data = next(r for r in edited.json()["recipients"] if r["id"] == priya_id)
    assert priya_data["address"] == "12th Main, Indiranagar, Bengaluru"
    assert priya_data["instructions"] == "Leave at gate"

    switched = client.patch(
        f"/api/group-orders/{gid}",
        headers=owner_headers,
        json={"name": "Arjun Grand Birthday", "active_recipient_id": priya_id},
    )
    assert switched.status_code == 200
    assert switched.json()["name"] == "Arjun Grand Birthday"
    assert switched.json()["active_recipient_id"] == priya_id

    # Cross-user access strictly denied with 404
    assert client.get(f"/api/group-orders/{gid}", headers=other_headers).status_code == 404
    assert (
        client.patch(
            f"/api/group-orders/{gid}",
            headers=other_headers,
            json={"name": "Hijacked"},
        ).status_code
        == 404
    )
    assert (
        client.post(
            f"/api/group-orders/{gid}/recipients",
            headers=other_headers,
            json={"name": "Eve", "city": "Delhi", "address": "CP Block A, Delhi"},
        ).status_code
        == 404
    )
    assert (
        client.delete(
            f"/api/group-orders/{gid}/recipients/{kabir_id}",
            headers=other_headers,
        ).status_code
        == 404
    )
    other_drafts = client.get("/api/group-orders", headers=other_headers).json()["drafts"]
    assert other_drafts == []

    # Owner removes Kabir
    removed = client.delete(f"/api/group-orders/{gid}/recipients/{kabir_id}", headers=owner_headers)
    assert removed.status_code == 200
    assert [r["id"] for r in removed.json()["recipients"]] == [rahul_id, priya_id]


def test_three_city_discovery_10km_diet_allergies_and_cross_city_rejection(
    group_api_env: tuple[TestClient, _AuthHelper, Session],
) -> None:
    client, auth, session = group_api_env
    headers = auth.headers_for()

    # Save global peanut allergy on user profile
    prof = client.put(
        "/api/users/me/profile",
        headers=headers,
        json={"excluded_allergens": ["peanuts"]},
    )
    assert prof.status_code == 200

    grp = client.post(
        "/api/group-orders",
        headers=headers,
        json={
            "name": "All India Celebration",
            "occasion": "Celebration",
            "recipients": [
                {
                    "name": "Rahul",
                    "city": "Hyderabad",
                    "address": "Jubilee Hills, Hyderabad",
                    "diet_type": "veg",
                },
                {
                    "name": "Priya",
                    "city": "Bengaluru",
                    "address": "Koramangala, Bengaluru",
                },
                {
                    "name": "Kabir",
                    "city": "Mumbai",
                    "address": "Bandra West, Mumbai",
                },
            ],
        },
    ).json()
    gid = grp["id"]
    rahul, priya, kabir = grp["recipients"]

    # Check 3 cities return distinct restaurants within 10 km
    city_rest_ids: dict[str, set[str]] = {}
    for rcp in (rahul, priya, kabir):
        res = client.get(
            f"/api/group-orders/{gid}/recipients/{rcp['id']}/restaurants",
            headers=headers,
        )
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["radius_km"] == 10.0
        assert body["items"], f"Expected restaurants in {rcp['city']}"
        for rest in body["items"]:
            assert rest["city"].lower() == rcp["city"].lower()
            if rest["distance_km"] is not None:
                assert rest["distance_km"] <= 10.0
        city_rest_ids[rcp["city"]] = {r["id"] for r in body["items"]}

    assert city_rest_ids["Hyderabad"].isdisjoint(city_rest_ids["Bengaluru"])
    assert city_rest_ids["Hyderabad"].isdisjoint(city_rest_ids["Mumbai"])
    assert city_rest_ids["Bengaluru"].isdisjoint(city_rest_ids["Mumbai"])

    # Rahul is veg + global peanuts allergy
    rahul_dishes = client.get(
        f"/api/group-orders/{gid}/recipients/{rahul['id']}/dishes",
        headers=headers,
        params={"limit": 25},
    ).json()["items"]
    assert rahul_dishes
    for d in rahul_dishes:
        assert d["veg_type"] == "veg"
        assert "peanuts" not in [a.lower() for a in (d.get("allergens") or [])]

    # Reject assigning a Bengaluru dish to Rahul (Hyderabad)
    bengaluru_dish = _pick_open_dish(client, headers, gid, priya["id"])
    bad_assign = client.put(
        f"/api/group-orders/{gid}/assignments",
        headers=headers,
        json={"dish_id": bengaluru_dish["id"], "recipient_id": rahul["id"]},
    )
    assert bad_assign.status_code in (400, 422)

    # Reject assigning a far-away (>10 km) coordinate restaurant for Priya
    mumbai_dish = _pick_open_dish(client, headers, gid, kabir["id"])
    mumbai_rest = session.get(Restaurant, mumbai_dish["restaurant_id"])
    assert mumbai_rest is not None
    bad_coords_rcp = client.patch(
        f"/api/group-orders/{gid}/recipients/{priya['id']}",
        headers=headers,
        json={"lat": 12.9716, "lng": 77.5946},
    )
    assert bad_coords_rcp.status_code == 200
    add_m = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": mumbai_dish["id"], "quantity": 1},
    )
    assert add_m.status_code == 201
    client.put(
        f"/api/group-orders/{gid}/assignments",
        headers=headers,
        json={"dish_id": mumbai_dish["id"], "recipient_id": priya["id"]},
    )
    preview_out_of_range = client.post(f"/api/group-orders/{gid}/preview", headers=headers, json={})
    assert preview_out_of_range.status_code in (400, 422)


def test_combined_checkout_totals_idempotency_and_persistence(
    group_api_env: tuple[TestClient, _AuthHelper, Session],
) -> None:
    client, auth, session = group_api_env
    headers = auth.headers_for()

    grp = client.post(
        "/api/group-orders",
        headers=headers,
        json={
            "name": "Diwali Family Dinner",
            "occasion": "Festival",
            "recipients": [
                {
                    "name": "Rahul",
                    "phone": "9000000001",
                    "city": "Hyderabad",
                    "address": "Hitech City, Hyderabad",
                },
                {
                    "name": "Priya",
                    "phone": "9000000002",
                    "city": "Bengaluru",
                    "address": "Indiranagar, Bengaluru",
                },
                {
                    "name": "Kabir",
                    "phone": "9000000003",
                    "city": "Mumbai",
                    "address": "Andheri West, Mumbai",
                },
            ],
        },
    ).json()
    gid = grp["id"]
    rahul, priya, kabir = grp["recipients"]

    d1 = _pick_open_dish(client, headers, gid, rahul["id"], max_price=400)
    d2 = _pick_open_dish(client, headers, gid, priya["id"], max_price=400)
    d3 = _pick_open_dish(client, headers, gid, kabir["id"], max_price=400)
    d4 = _pick_open_dish(
        client,
        headers,
        gid,
        rahul["id"],
        exclude_dish_ids={d1["id"]},
        exclude_rest_ids={d1["restaurant_id"]},
        max_price=400,
    )

    for dish, rcp, qty in ((d1, rahul, 1), (d4, rahul, 1), (d2, priya, 2), (d3, kabir, 1)):
        add = client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": dish["id"], "quantity": qty},
        )
        assert add.status_code == 201, add.text
        assign = client.put(
            f"/api/group-orders/{gid}/assignments",
            headers=headers,
            json={"dish_id": dish["id"], "recipient_id": rcp["id"]},
        )
        assert assign.status_code == 200, assign.text

    # Update quantity & confirm assignment preserved
    upd = client.patch(f"/api/cart/items/{d2['id']}", headers=headers, json={"quantity": 1})
    assert upd.status_code == 200

    # Preview combined checkout (server computes totals — no client total accepted)
    prev_resp = client.post(f"/api/group-orders/{gid}/preview", headers=headers, json={})
    assert prev_resp.status_code == 200, prev_resp.text
    preview = prev_resp.json()
    assert preview["is_multi_restaurant"] is True
    assert len(preview["orders"]) == len(
        {
            (d1["restaurant_id"], rahul["id"]),
            (d4["restaurant_id"], rahul["id"]),
            (d2["restaurant_id"], priya["id"]),
            (d3["restaurant_id"], kabir["id"]),
        }
    )
    expected_count = len(preview["orders"])
    assert expected_count == 4  # 2 restaurants for Rahul + 1 Priya + 1 Kabir

    db_subtotal = (
        Decimal(str(d1["price"]))
        + Decimal(str(d4["price"]))
        + Decimal(str(d2["price"]))
        + Decimal(str(d3["price"]))
    )
    assert Decimal(str(preview["combined_subtotal"])) == db_subtotal
    expected_delivery = Decimal(str(preview["combined_delivery_fee"]))
    expected_tax = Decimal(str(preview["combined_tax"]))
    expected_grand = db_subtotal + expected_delivery + expected_tax
    assert Decimal(str(preview["combined_total_amount"])) == expected_grand

    group_ids = {o["order"]["safety_summary"]["checkout_group_id"] for o in preview["orders"]}
    assert len(group_ids) == 1
    checkout_group_id = next(iter(group_ids))
    assert all(o["order"]["safety_summary"]["group_order_id"] == gid for o in preview["orders"])

    # Cross-user confirm denied
    other_headers = auth.headers_for()
    assert (
        client.post(
            f"/api/group-orders/{gid}/confirm",
            headers=other_headers,
            json={
                "order_id": preview["order"]["id"],
                "confirmation_token": preview["confirmation_token"],
                "idempotency_key": "steal-key",
                "user_confirmed": True,
                "high_value_confirmed": True,
            },
        ).status_code
        == 404
    )

    # Confirm atomically
    high_val = bool(preview["requires_high_value_confirmation"])
    idem_key = f"grp-confirm-{uuid.uuid4().hex}"
    conf_resp = client.post(
        f"/api/group-orders/{gid}/confirm",
        headers=headers,
        json={
            "order_id": preview["order"]["id"],
            "confirmation_token": preview["confirmation_token"],
            "idempotency_key": idem_key,
            "user_confirmed": True,
            "high_value_confirmed": high_val,
        },
    )
    assert conf_resp.status_code == 200, conf_resp.text
    confirmed = conf_resp.json()
    assert confirmed["replayed"] is False
    assert len(confirmed["orders"]) == expected_count
    assert all(o["status"] == "confirmed" for o in confirmed["orders"])
    assert all(
        o["safety_summary"]["checkout_group_id"] == checkout_group_id for o in confirmed["orders"]
    )

    # Idempotent retry returns identical orders with no duplicates
    replay_resp = client.post(
        f"/api/group-orders/{gid}/confirm",
        headers=headers,
        json={
            "order_id": preview["order"]["id"],
            "confirmation_token": preview["confirmation_token"],
            "idempotency_key": idem_key,
            "user_confirmed": True,
            "high_value_confirmed": high_val,
        },
    )
    assert replay_resp.status_code == 200, replay_resp.text
    assert replay_resp.json()["replayed"] is True
    assert len(replay_resp.json()["orders"]) == expected_count

    # DB contains exact confirmed orders for this group
    db_orders = list(
        session.scalars(select(Order).where(Order.status == "confirmed")).all()
    )
    assert len(db_orders) == expected_count

    # Reconstructed confirmed group visible via GET /api/group-orders even if memory store cleared
    get_group_order_store().clear()
    listed = client.get("/api/group-orders", headers=headers)
    assert listed.status_code == 200
    assert len(listed.json()["confirmed_groups"]) == 1
    assert listed.json()["confirmed_groups"][0]["id"] == gid
    assert len(listed.json()["confirmed_groups"][0]["orders"]) == expected_count

    # Existing individual checkout still works afterward
    ind_add = client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": d1["id"], "quantity": 1},
    )
    assert ind_add.status_code == 201
    ind_prev = client.post(
        "/api/orders/preview",
        headers=headers,
        json={"delivery_address": "10 Main St, Hyderabad"},
    )
    assert ind_prev.status_code == 200, ind_prev.text
    ind_conf = client.post(
        "/api/orders/confirm",
        headers=headers,
        json={
            "order_id": ind_prev.json()["order"]["id"],
            "confirmation_token": ind_prev.json()["confirmation_token"],
            "idempotency_key": f"ind-{uuid.uuid4().hex}",
            "user_confirmed": True,
            "high_value_confirmed": ind_prev.json()["requires_high_value_confirmation"],
        },
    )
    assert ind_conf.status_code == 200, ind_conf.text
    assert ind_conf.json()["order"]["status"] == "confirmed"


def test_price_change_and_closed_destination_prevent_partial_confirmation(
    group_api_env: tuple[TestClient, _AuthHelper, Session],
) -> None:
    client, auth, session = group_api_env
    headers = auth.headers_for()

    grp = client.post(
        "/api/group-orders",
        headers=headers,
        json={
            "name": "Atomic Test",
            "occasion": "Party",
            "recipients": [
                {"name": "Rahul", "city": "Hyderabad", "address": "Gachibowli, Hyderabad"},
                {"name": "Priya", "city": "Bengaluru", "address": "Whitefield, Bengaluru"},
            ],
        },
    ).json()
    gid = grp["id"]
    rahul, priya = grp["recipients"]

    d1 = _pick_open_dish(client, headers, gid, rahul["id"], max_price=350)
    d2 = _pick_open_dish(client, headers, gid, priya["id"], max_price=350)
    for dish, rcp in ((d1, rahul), (d2, priya)):
        add_r = client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": dish["id"], "quantity": 1},
        )
        assert add_r.status_code == 201
        assert client.put(
            f"/api/group-orders/{gid}/assignments",
            headers=headers,
            json={"dish_id": dish["id"], "recipient_id": rcp["id"]},
        ).status_code == 200

    # 1) Price change between preview and confirm blocks ALL destination orders
    prev1 = client.post(f"/api/group-orders/{gid}/preview", headers=headers, json={}).json()
    dish2_row = session.get(Dish, d2["id"])
    assert dish2_row is not None
    orig_price = dish2_row.price
    dish2_row.price = orig_price + 99
    session.flush()

    fail_price = client.post(
        f"/api/group-orders/{gid}/confirm",
        headers=headers,
        json={
            "order_id": prev1["order"]["id"],
            "confirmation_token": prev1["confirmation_token"],
            "idempotency_key": f"price-fail-{uuid.uuid4().hex}",
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert fail_price.status_code in (400, 409, 422)
    assert session.scalars(select(Order).where(Order.status == "confirmed")).all() == []

    # Restore price and test closed destination restaurant
    dish2_row.price = orig_price
    session.flush()
    prev2 = client.post(f"/api/group-orders/{gid}/preview", headers=headers, json={}).json()
    rest2_row = session.get(Restaurant, d2["restaurant_id"])
    assert rest2_row is not None
    rest2_row.is_open = False
    session.flush()

    fail_closed = client.post(
        f"/api/group-orders/{gid}/confirm",
        headers=headers,
        json={
            "order_id": prev2["order"]["id"],
            "confirmation_token": prev2["confirmation_token"],
            "idempotency_key": f"closed-fail-{uuid.uuid4().hex}",
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert fail_closed.status_code in (400, 409, 422)
    assert session.scalars(select(Order).where(Order.status == "confirmed")).all() == []


def test_high_value_gate_applies_to_combined_group_total(
    group_api_env: tuple[TestClient, _AuthHelper, Session],
) -> None:
    client, auth, _ = group_api_env
    headers = auth.headers_for()

    grp = client.post(
        "/api/group-orders",
        headers=headers,
        json={
            "name": "Big Feast",
            "occasion": "Celebration",
            "recipients": [
                {"name": "Rahul", "city": "Hyderabad", "address": "Madhapur, Hyderabad"},
                {"name": "Priya", "city": "Bengaluru", "address": "HSR Layout, Bengaluru"},
            ],
        },
    ).json()
    gid = grp["id"]
    rahul, priya = grp["recipients"]

    d1 = _pick_open_dish(client, headers, gid, rahul["id"], max_price=400)
    d2 = _pick_open_dish(client, headers, gid, priya["id"], max_price=400)
    for dish, rcp in ((d1, rahul), (d2, priya)):
        add_r = client.post(
            "/api/cart/items",
            headers=headers,
            json={"dish_id": dish["id"], "quantity": 6},
        )
        assert add_r.status_code == 201
        assert client.put(
            f"/api/group-orders/{gid}/assignments",
            headers=headers,
            json={"dish_id": dish["id"], "recipient_id": rcp["id"]},
        ).status_code == 200

    preview = client.post(f"/api/group-orders/{gid}/preview", headers=headers, json={}).json()
    assert Decimal(str(preview["combined_total_amount"])) > Decimal("2000")
    assert preview["requires_high_value_confirmation"] is True

    blocked = client.post(
        f"/api/group-orders/{gid}/confirm",
        headers=headers,
        json={
            "order_id": preview["order"]["id"],
            "confirmation_token": preview["confirmation_token"],
            "idempotency_key": f"hv-{uuid.uuid4().hex}",
            "user_confirmed": True,
            "high_value_confirmed": False,
        },
    )
    assert blocked.status_code == 409
    assert blocked.json()["code"] == "high_value_confirmation_required"
