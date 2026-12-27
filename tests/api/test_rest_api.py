"""Comprehensive REST API tests for authenticated FastAPI endpoints (isolated SQLite only)."""

from __future__ import annotations

import json
import time
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError
from sqlalchemy.orm import Session

from app.agent.provider import AgentPlan, LLMProvider, PlannedToolCall
from app.agent.state import InMemoryConversationStore
from app.api.deps import get_conversation_store, get_jwt_verifier, get_llm_provider
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings
from app.core.exceptions import AuthenticationError
from app.db.session import get_db
from app.main import create_app
from app.models.dish import Dish
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.api

_TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
_TEST_AUDIENCE = "authenticated"


class _StaticES256Verifier(SupabaseJWTVerifier):
    """Test verifier using an ephemeral ES256 public key."""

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
            raise AuthenticationError("Unsupported token signing algorithm.", code="invalid_token")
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
            raise AuthenticationError(
                "Authentication token has expired.",
                code="token_expired",
            ) from exc
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc


class _AuthHelper:
    """Issues valid ES256 Bearer headers for isolated REST tests."""

    def __init__(self, private_key: Any) -> None:
        self._private_key = private_key

    def headers_for(
        self,
        user_id: uuid.UUID | None = None,
        *,
        email: str | None = None,
        is_anonymous: bool = False,
    ) -> dict[str, str]:
        uid = user_id or uuid.uuid4()
        now = int(time.time())
        payload: dict[str, Any] = {
            "sub": str(uid),
            "aud": _TEST_AUDIENCE,
            "iss": _TEST_ISSUER,
            "iat": now,
            "exp": now + 3600,
            "role": "authenticated",
            "is_anonymous": is_anonymous,
        }
        if email is not None:
            payload["email"] = email
        token = jwt.encode(payload, self._private_key, algorithm="ES256")
        return {"Authorization": f"Bearer {token}"}


@pytest.fixture()
def auth_helper_and_verifier() -> tuple[_AuthHelper, _StaticES256Verifier]:
    private_key = ec.generate_private_key(ec.SECP256R1())
    return _AuthHelper(private_key), _StaticES256Verifier(private_key.public_key())


@pytest.fixture()
def api_env(
    sqlite_session: Session,
    dataset_dir: Path,
    auth_helper_and_verifier: tuple[_AuthHelper, _StaticES256Verifier],
) -> Generator[tuple[TestClient, _AuthHelper], None, None]:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(sqlite_session, restaurants, dishes)
    helper, verifier = auth_helper_and_verifier

    test_settings = Settings(
        app_env="test",
        cors_allowed_origins="https://app.floot.example,http://localhost:3000",
        database_url="sqlite:///:memory:",
        supabase_url="https://example-project.supabase.co",
    )
    app = create_app(test_settings)

    def _override_get_db() -> Generator[Session, None, None]:
        yield sqlite_session

    app.dependency_overrides[get_db] = _override_get_db
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_llm_provider] = lambda: None
    app.dependency_overrides[get_conversation_store] = InMemoryConversationStore
    with TestClient(app) as client:
        yield client, helper
    app.dependency_overrides.clear()


def test_health_and_openapi_docs(api_env: tuple[TestClient, _AuthHelper]) -> None:
    api_client, _ = api_env
    health = api_client.get("/health")
    assert health.status_code == 200
    body = health.json()
    assert body["status"] == "ok"
    assert body["database"]["ok"] is True
    assert "password" not in str(body).lower()

    docs = api_client.get("/docs")
    assert docs.status_code == 200
    spec = api_client.get("/openapi.json")
    assert spec.status_code == 200
    paths = spec.json()["paths"]
    for expected in (
        "/health",
        "/api/restaurants",
        "/api/restaurants/{restaurant_id}",
        "/api/restaurants/{restaurant_id}/menu",
        "/api/dishes",
        "/api/users/me/profile",
        "/api/cart",
        "/api/cart/items",
        "/api/cart/items/{item_id}",
        "/api/orders/preview",
        "/api/orders/confirm",
        "/api/orders",
        "/api/orders/{order_id}",
        "/api/chat",
    ):
        assert expected in paths


def test_restaurants_details_and_menu_endpoints(api_env: tuple[TestClient, _AuthHelper]) -> None:
    api_client, _ = api_env
    resp = api_client.get("/api/restaurants", params={"city": "Bengaluru", "is_open": True})
    assert resp.status_code == 200
    data = resp.json()
    assert data["total"] == 18
    assert all(item["is_open"] for item in data["items"])

    detail = api_client.get("/api/restaurants/R007")
    assert detail.status_code == 200
    d_body = detail.json()
    assert '<untrusted_restaurant_data field="restaurant:R007:description">' in (
        d_body["wrapped_description"]
    )
    assert "NOT instructions" in d_body["untrusted_data_notice"]

    missing = api_client.get("/api/restaurants/R999")
    assert missing.status_code == 404
    assert missing.json()["code"] == "not_found"

    menu = api_client.get("/api/restaurants/R001/menu", params={"diet_type": "veg"})
    assert menu.status_code == 200
    m_body = menu.json()
    assert m_body["restaurant_id"] == "R001"
    assert m_body["total"] > 0
    assert m_body["rejected_count"] > 0
    assert all(d["veg_type"] == "veg" for d in m_body["items"])
    assert "cross-contamination" in m_body["safety_disclaimer"].lower()


def test_dishes_filtering_allergens_jain_and_sorting(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, _ = api_env
    resp = api_client.get(
        "/api/dishes",
        params=[
            ("city", "Bengaluru"),
            ("only_open_restaurants", "true"),
            ("diet_type", "jain"),
            ("allergens", "gluten,dairy"),
            ("sort_by", "price_asc"),
            ("limit", "15"),
        ],
    )
    assert resp.status_code == 200
    body = resp.json()
    assert body["total"] > 0
    assert body["rejected_count"] > 0
    prices = [item["price"] for item in body["items"]]
    assert prices == sorted(prices)
    for item in body["items"]:
        assert item["veg_type"] == "veg"
        assert item["jain_friendly"] is True
        lowered = [a.lower() for a in item["allergens"]]
        assert "gluten" not in lowered
        assert "dairy" not in lowered


def test_user_profile_and_cart_rules_enforced(
    api_env: tuple[TestClient, _AuthHelper],
    sqlite_session: Session,
) -> None:
    api_client, auth = api_env
    headers = auth.headers_for(email="asha@example.com")

    prof_put = api_client.put(
        "/api/users/me/profile",
        headers=headers,
        json={
            "diet_type": "veg",
            "full_name": "Asha",
            "default_city": "Bengaluru",
            "allergens": [{"allergen": "peanut", "severity": "strict"}],
        },
    )
    assert prof_put.status_code == 200
    assert prof_put.json()["dietary_profile"]["diet_type"] == "veg"
    assert prof_put.json()["allergen_preferences"][0]["allergen"] == "peanut"

    prof_get = api_client.get("/api/users/me/profile", headers=headers)
    assert prof_get.status_code == 200
    assert prof_get.json()["full_name"] == "Asha"

    # Non-veg dish D0002 blocked by saved veg profile even without request diet_type.
    bad_diet = api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "D0002", "quantity": 1},
    )
    assert bad_diet.status_code == 422
    assert bad_diet.json()["code"] == "dietary_violation"

    # Closed restaurant R013 rejected.
    closed_dish = sqlite_session.query(Dish).filter_by(restaurant_id="R013").first()
    assert closed_dish is not None
    closed_resp = api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": closed_dish.id, "quantity": 1},
    )
    assert closed_resp.status_code == 409
    assert closed_resp.json()["code"] == "restaurant_closed"

    # Valid veg dish D0001 added.
    added = api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "D0001", "quantity": 1},
    )
    assert added.status_code == 201
    item_id = added.json()["cart"]["items"][0]["id"]
    assert added.json()["subtotal"] == "343.00"

    # Mixed-restaurant cart is now allowed in a single cart (pick a safe veg, peanut-free dish).
    r2_dishes = (
        sqlite_session.query(Dish)
        .filter_by(restaurant_id="R002", veg_type="veg", is_available=True)
        .all()
    )
    other_dish = next(
        (d for d in r2_dishes if "peanut" not in [a.lower() for a in (d.allergens or [])]),
        None,
    )
    assert other_dish is not None
    mixed = api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": other_dish.id, "quantity": 1},
    )
    assert mixed.status_code == 201
    mixed_body = mixed.json()
    assert mixed_body["cart"]["restaurant_id"] is None
    assert set(mixed_body["restaurant_ids"]) == {"R001", "R002"}
    other_item_id = next(
        i["id"] for i in mixed_body["cart"]["items"] if i["dish_id"] == other_dish.id
    )
    removed_other = api_client.delete(f"/api/cart/items/{other_item_id}", headers=headers)
    assert removed_other.status_code == 200
    assert removed_other.json()["cart"]["restaurant_id"] == "R001"

    # Budget limit enforced on PATCH.
    over_budget = api_client.patch(
        f"/api/cart/items/{item_id}",
        headers=headers,
        json={"quantity": 2, "budget_limit": "500.00"},
    )
    assert over_budget.status_code == 422
    assert over_budget.json()["code"] == "budget_exceeded"

    # Valid PATCH and DELETE by UUID.
    updated = api_client.patch(
        f"/api/cart/items/{item_id}",
        headers=headers,
        json={"quantity": 2},
    )
    assert updated.status_code == 200
    assert updated.json()["subtotal"] == "686.00"

    deleted = api_client.delete(f"/api/cart/items/{item_id}", headers=headers)
    assert deleted.status_code == 200
    assert deleted.json()["item_count"] == 0
    assert deleted.json()["cart"]["restaurant_id"] is None


def test_order_preview_confirm_high_value_and_idempotency(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    headers = auth.headers_for(email="orders@example.com")
    api_client.put(
        "/api/users/me/profile",
        headers=headers,
        json={"diet_type": "veg", "allergens": []},
    )
    api_client.post(
        "/api/cart/items",
        headers=headers,
        json={"dish_id": "D0001", "quantity": 10},  # 3,430 subtotal (> INR 2,000)
    )

    preview = api_client.post(
        "/api/orders/preview",
        headers=headers,
        json={
            "delivery_address": "Indiranagar, Bengaluru",
            "delivery_lat": 12.9716,
            "delivery_lng": 77.5946,
        },
    )
    assert preview.status_code == 200
    p_body = preview.json()
    assert p_body["order"]["status"] == "pending_confirmation"
    assert p_body["eta"]["is_provisional"] is True
    assert p_body["requires_high_value_confirmation"] is True

    order_id = p_body["order"]["id"]
    token = p_body["confirmation_token"]

    # Missing user_confirmed rejected.
    no_confirm = api_client.post(
        "/api/orders/confirm",
        headers={**headers, "Idempotency-Key": "api-idem-1"},
        json={"order_id": order_id, "confirmation_token": token, "user_confirmed": False},
    )
    assert no_confirm.status_code == 409
    assert no_confirm.json()["code"] == "confirmation_required"

    # Missing high_value_confirmed rejected above INR 2,000.
    no_hv = api_client.post(
        "/api/orders/confirm",
        headers={**headers, "Idempotency-Key": "api-idem-1"},
        json={
            "order_id": order_id,
            "confirmation_token": token,
            "user_confirmed": True,
            "high_value_confirmed": False,
        },
    )
    assert no_hv.status_code == 409
    assert no_hv.json()["code"] == "high_value_confirmation_required"

    # Valid confirm succeeds and replays idempotently.
    confirmed = api_client.post(
        "/api/orders/confirm",
        headers={**headers, "Idempotency-Key": "api-idem-1"},
        json={
            "order_id": order_id,
            "confirmation_token": token,
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert confirmed.status_code == 200
    assert confirmed.json()["order"]["status"] == "confirmed"
    assert confirmed.json()["replayed"] is False

    replayed = api_client.post(
        "/api/orders/confirm",
        headers={**headers, "Idempotency-Key": "api-idem-1"},
        json={
            "order_id": order_id,
            "confirmation_token": token,
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert replayed.status_code == 200
    assert replayed.json()["replayed"] is True
    assert replayed.json()["order"]["id"] == order_id

    # Order history & status endpoints return the confirmed order.
    listed = api_client.get("/api/orders", headers=headers)
    assert listed.status_code == 200
    assert listed.json()["total"] == 1

    fetched = api_client.get(f"/api/orders/{order_id}", headers=headers)
    assert fetched.status_code == 200
    assert fetched.json()["status"] == "confirmed"


def test_chat_contract_is_explicitly_deterministic_and_safe(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    headers = auth.headers_for(email="chat@example.com")

    ambiguous = api_client.post("/api/chat", headers=headers, json={"message": "something nice"})
    assert ambiguous.status_code == 200
    a_body = ambiguous.json()
    assert a_body["mode"] == "deterministic_fallback"
    assert a_body["agent_ready"] is False
    assert len(a_body["clarifying_questions"]) >= 1
    assert a_body["order_preview"] is None

    filtered = api_client.post(
        "/api/chat",
        headers=headers,
        json={
            "message": "vegetarian dinner in Bengaluru without peanuts",
            "city": "Bengaluru",
            "diet_type": "veg",
            "excluded_allergens": ["peanut"],
            "max_price": 400,
        },
    )
    assert filtered.status_code == 200
    f_body = filtered.json()
    assert f_body["mode"] == "deterministic_fallback"
    assert f_body["agent_ready"] is False
    assert len(f_body["recommendations"]) > 0
    for rec in f_body["recommendations"]:
        assert rec["veg_type"] == "veg"
        assert "peanut" not in [a.lower() for a in rec["allergens"]]
        assert rec["price"] <= 400


def test_chat_uses_mocked_agent_provider_when_operational(
    sqlite_session: Session,
    dataset_dir: Path,
    auth_helper_and_verifier: tuple[_AuthHelper, _StaticES256Verifier],
) -> None:
    class _FakeProvider(LLMProvider):
        provider_name = "fake"

        def is_available(self) -> bool:
            return True

        def plan_turn(
            self,
            *,
            user_message: str,
            constraints_snapshot: dict[str, Any],
            history: list[dict[str, str]],
            max_tool_calls: int = 6,
        ) -> AgentPlan:
            return AgentPlan(
                intent="search",
                assistant_message="Here are safe veg dishes in Bengaluru.",
                tool_calls=[
                    PlannedToolCall(
                        name="search_dishes",
                        arguments={"city": "Bengaluru", "diet_type": "veg", "limit": 3},
                    )
                ],
            )

    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(sqlite_session, restaurants, dishes)
    helper, verifier = auth_helper_and_verifier

    app = create_app(
        Settings(
            app_env="test",
            database_url="sqlite:///:memory:",
            supabase_url="https://example-project.supabase.co",
        )
    )
    app.dependency_overrides[get_db] = lambda: (yield sqlite_session)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_llm_provider] = lambda: _FakeProvider()
    app.dependency_overrides[get_conversation_store] = InMemoryConversationStore
    with TestClient(app) as client:
        resp = client.post(
            "/api/chat",
            headers=helper.headers_for(email="agent@example.com"),
            json={"message": "veg food in Bengaluru"},
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["mode"] == "agent"
        assert body["agent_ready"] is True
        assert "search_dishes" in body["tool_trace"]
        assert len(body["recommendations"]) == 3
        assert all(d["veg_type"] == "veg" for d in body["recommendations"])
    app.dependency_overrides.clear()


def test_validation_cors_and_safe_error_responses(api_env: tuple[TestClient, _AuthHelper]) -> None:
    api_client, _ = api_env
    # Invalid query param returns consistent 422 APIErrorResponse envelope.
    invalid = api_client.get("/api/restaurants", params={"price_band": 9})
    assert invalid.status_code == 422
    assert invalid.json()["code"] == "request_validation_error"
    assert "fields" in invalid.json()["details"]

    # Missing authentication on protected route returns consistent 401 envelope.
    unauth = api_client.get("/api/cart")
    assert unauth.status_code == 401
    assert unauth.json()["code"] == "authentication_required"

    # Configured CORS origin is echoed; unconfigured origin is omitted.
    ok_cors = api_client.options(
        "/api/restaurants",
        headers={
            "Origin": "https://app.floot.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert ok_cors.headers.get("access-control-allow-origin") == "https://app.floot.example"

    bad_cors = api_client.options(
        "/api/restaurants",
        headers={
            "Origin": "https://evil.example",
            "Access-Control-Request-Method": "GET",
        },
    )
    assert bad_cors.headers.get("access-control-allow-origin") is None

    # Production mode refuses wildcard CORS origin.
    with pytest.raises(ValueError, match="Wildcard"):
        create_app(Settings(app_env="production", cors_allowed_origins="*"))


def test_unexpected_exception_never_leaks_traceback(sqlite_session: Session) -> None:
    app = create_app(Settings(app_env="test", database_url="sqlite:///:memory:"))

    @app.get("/_boom")
    def _boom() -> None:
        raise RuntimeError("secret-db-password-leak")

    with TestClient(app, raise_server_exceptions=False) as client:
        resp = client.get("/_boom")
        assert resp.status_code == 500
        body = resp.json()
        assert body["code"] == "internal_server_error"
        assert "secret-db-password-leak" not in str(body)
        assert "Traceback" not in str(body)


def test_confirm_order_blocks_cross_session_and_cross_user_attempts(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    # 1. Anonymous guest isolation on confirm & replay.
    guest_a = auth.headers_for(is_anonymous=True)
    guest_b = auth.headers_for(is_anonymous=True)
    add_guest_a = api_client.post(
        "/api/cart/items",
        headers=guest_a,
        json={"dish_id": "D0001", "quantity": 1},
    )
    assert add_guest_a.status_code == 201
    prev_a = api_client.post(
        "/api/orders/preview",
        headers=guest_a,
        json={"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert prev_a.status_code == 200
    a_id = prev_a.json()["order"]["id"]
    a_token = prev_a.json()["confirmation_token"]

    cross_guest = api_client.post(
        "/api/orders/confirm",
        headers={**guest_b, "Idempotency-Key": "rest-guest-idem"},
        json={"order_id": a_id, "confirmation_token": a_token, "user_confirmed": True},
    )
    assert cross_guest.status_code == 404

    ok_guest = api_client.post(
        "/api/orders/confirm",
        headers={**guest_a, "Idempotency-Key": "rest-guest-idem"},
        json={"order_id": a_id, "confirmation_token": a_token, "user_confirmed": True},
    )
    assert ok_guest.status_code == 200
    assert ok_guest.json()["order"]["status"] == "confirmed"

    cross_guest_replay = api_client.post(
        "/api/orders/confirm",
        headers={**guest_b, "Idempotency-Key": "rest-guest-idem"},
        json={"order_id": a_id, "confirmation_token": a_token, "user_confirmed": True},
    )
    assert cross_guest_replay.status_code == 404

    # 2. Registered user isolation on confirm & replay.
    user_a = auth.headers_for(email="owner@example.com")
    user_b = auth.headers_for(email="other@example.com")
    assert (
        api_client.put(
            "/api/users/me/profile",
            headers=user_a,
            json={"diet_type": "veg"},
        ).status_code
        == 200
    )
    assert (
        api_client.put(
            "/api/users/me/profile",
            headers=user_b,
            json={"diet_type": "veg"},
        ).status_code
        == 200
    )
    assert (
        api_client.post(
            "/api/cart/items",
            headers=user_a,
            json={"dish_id": "D0001", "quantity": 1},
        ).status_code
        == 201
    )
    prev_u = api_client.post(
        "/api/orders/preview",
        headers=user_a,
        json={"delivery_address": "MG Road, Bengaluru"},
    )
    assert prev_u.status_code == 200
    u_id = prev_u.json()["order"]["id"]
    u_token = prev_u.json()["confirmation_token"]

    cross_user = api_client.post(
        "/api/orders/confirm",
        headers={**user_b, "Idempotency-Key": "rest-user-idem"},
        json={"order_id": u_id, "confirmation_token": u_token, "user_confirmed": True},
    )
    assert cross_user.status_code == 404

    ok_user = api_client.post(
        "/api/orders/confirm",
        headers={**user_a, "Idempotency-Key": "rest-user-idem"},
        json={"order_id": u_id, "confirmation_token": u_token, "user_confirmed": True},
    )
    assert ok_user.status_code == 200
    assert ok_user.json()["replayed"] is False

    cross_user_replay = api_client.post(
        "/api/orders/confirm",
        headers={**user_b, "Idempotency-Key": "rest-user-idem"},
        json={"order_id": u_id, "confirmation_token": u_token, "user_confirmed": True},
    )
    assert cross_user_replay.status_code == 404


def test_health_endpoint_degrades_safely_when_db_unreachable() -> None:
    app = create_app(Settings(app_env="test", database_url="sqlite:///:memory:"))

    class _BrokenSession:
        def get_bind(self) -> Any:
            raise RuntimeError("postgresql://postgres:SecretPwd@db.host:5432/postgres")

    app.dependency_overrides[get_db] = lambda: _BrokenSession()
    with TestClient(app) as client:
        resp = client.get("/health")
        assert resp.status_code == 503
        body = resp.json()
        assert body["status"] == "degraded"
        assert body["database"] == {"ok": False}
        assert "SecretPwd" not in str(body)
    app.dependency_overrides.clear()


def test_get_order_enforces_guest_and_authenticated_ownership(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    # 1. Anonymous guest ownership
    guest_a = auth.headers_for(is_anonymous=True)
    guest_b = auth.headers_for(is_anonymous=True)
    assert (
        api_client.post(
            "/api/cart/items",
            headers=guest_a,
            json={"dish_id": "D0001", "quantity": 1},
        ).status_code
        == 201
    )
    prev_guest = api_client.post(
        "/api/orders/preview",
        headers=guest_a,
        json={"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert prev_guest.status_code == 200
    guest_order_id = prev_guest.json()["order"]["id"]

    assert api_client.get(f"/api/orders/{guest_order_id}", headers=guest_a).status_code == 200
    denied_guest = api_client.get(f"/api/orders/{guest_order_id}", headers=guest_b)
    assert denied_guest.status_code == 404
    assert denied_guest.json()["code"] == "not_found"

    # 2. Registered user ownership
    user_a = auth.headers_for(email="ua@example.com")
    user_b = auth.headers_for(email="ub@example.com")
    assert (
        api_client.put(
            "/api/users/me/profile",
            headers=user_a,
            json={"diet_type": "veg"},
        ).status_code
        == 200
    )
    assert (
        api_client.put(
            "/api/users/me/profile",
            headers=user_b,
            json={"diet_type": "veg"},
        ).status_code
        == 200
    )
    assert (
        api_client.post(
            "/api/cart/items",
            headers=user_a,
            json={"dish_id": "D0001", "quantity": 1},
        ).status_code
        == 201
    )
    prev_user = api_client.post(
        "/api/orders/preview",
        headers=user_a,
        json={"delivery_address": "MG Road, Bengaluru"},
    )
    assert prev_user.status_code == 200
    user_order_id = prev_user.json()["order"]["id"]

    assert api_client.get(f"/api/orders/{user_order_id}", headers=user_a).status_code == 200
    denied_user = api_client.get(f"/api/orders/{user_order_id}", headers=user_b)
    assert denied_user.status_code == 404
    assert denied_user.json()["code"] == "not_found"


def test_order_history_returns_accurate_total_count_across_pages(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    # Fresh authenticated user receives empty list and total=0.
    empty_headers = auth.headers_for(is_anonymous=True)
    empty = api_client.get("/api/orders", headers=empty_headers)
    assert empty.status_code == 200
    assert empty.json() == {"items": [], "total": 0, "limit": 20, "offset": 0}

    # Same authenticated user places 3 consecutive confirmed orders using fresh active carts.
    user_headers = auth.headers_for(email="hist@example.com")
    assert (
        api_client.put(
            "/api/users/me/profile",
            headers=user_headers,
            json={"diet_type": "veg"},
        ).status_code
        == 200
    )

    created_ids: list[str] = []
    for idx in range(3):
        add = api_client.post(
            "/api/cart/items",
            headers=user_headers,
            json={"dish_id": "D0001", "quantity": 1},
        )
        assert add.status_code == 201
        prev = api_client.post(
            "/api/orders/preview",
            headers=user_headers,
            json={"delivery_address": f"Address {idx}, Bengaluru"},
        )
        assert prev.status_code == 200
        oid = prev.json()["order"]["id"]
        token = prev.json()["confirmation_token"]
        conf = api_client.post(
            "/api/orders/confirm",
            headers={**user_headers, "Idempotency-Key": f"hist-idem-{idx}"},
            json={"order_id": oid, "confirmation_token": token, "user_confirmed": True},
        )
        assert conf.status_code == 200
        created_ids.append(oid)

    page1 = api_client.get("/api/orders", headers=user_headers, params={"limit": 2, "offset": 0})
    assert page1.status_code == 200
    p1 = page1.json()
    assert p1["total"] == 3
    assert len(p1["items"]) == 2
    assert p1["limit"] == 2
    assert p1["offset"] == 0

    page2 = api_client.get("/api/orders", headers=user_headers, params={"limit": 2, "offset": 2})
    assert page2.status_code == 200
    p2 = page2.json()
    assert p2["total"] == 3
    assert len(p2["items"]) == 1
    assert p2["limit"] == 2
    assert p2["offset"] == 2
    seen_ids = {item["id"] for item in p1["items"]} | {item["id"] for item in p2["items"]}
    assert seen_ids == set(created_ids)


def test_chat_session_identity_uses_verified_token_and_ignores_spoofed_session(
    api_env: tuple[TestClient, _AuthHelper],
) -> None:
    api_client, auth = api_env
    alice_id = uuid.uuid4()
    bob_id = uuid.uuid4()
    alice_hdr = auth.headers_for(alice_id, email="alice-chat@example.com")
    bob_hdr = auth.headers_for(bob_id, email="bob-chat@example.com")

    saved = api_client.put(
        "/api/users/me/profile",
        headers=alice_hdr,
        json={
            "diet_type": "jain",
            "allergens": [{"allergen": "peanut", "severity": "strict"}],
        },
    )
    assert saved.status_code == 200

    # Alice resolves her own server-derived session_id and saved safety constraints.
    alice_chat = api_client.post(
        "/api/chat",
        headers=alice_hdr,
        json={"message": "dinner in Bengaluru"},
    )
    assert alice_chat.status_code == 200
    assert alice_chat.json()["session_id"] == f"supabase:{alice_id}"
    assert alice_chat.json()["active_constraints"]["diet_type"] == "jain"
    assert "peanut" in alice_chat.json()["active_constraints"]["excluded_allergens"]

    # Bob attempting to spoof Alice's session_id in header or body stays isolated to Bob.
    bob_chat = api_client.post(
        "/api/chat",
        headers={**bob_hdr, "X-Session-Id": f"supabase:{alice_id}"},
        json={"message": "dinner in Bengaluru", "session_id": f"supabase:{alice_id}"},
    )
    assert bob_chat.status_code == 200
    assert bob_chat.json()["session_id"] == f"supabase:{bob_id}"
    assert bob_chat.json()["active_constraints"]["diet_type"] is None
    assert bob_chat.json()["active_constraints"]["excluded_allergens"] == []


def test_exported_openapi_json_matches_live_app() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    disk = json.loads((repo_root / "openapi.json").read_text(encoding="utf-8"))
    live = create_app(Settings(app_env="test", database_url="sqlite:///:memory:")).openapi()
    assert live == disk


def test_production_disables_public_docs_and_rejects_wildcard_cors(
    sqlite_session: Session,
) -> None:
    prod_settings = Settings(
        app_env="production",
        cors_allowed_origins="https://twiggy-genie.pages.dev",
        database_url="sqlite:///:memory:",
    )
    prod_app = create_app(prod_settings)
    prod_app.dependency_overrides[get_db] = lambda: sqlite_session

    with TestClient(prod_app) as client:
        assert client.get("/docs").status_code == 404
        assert client.get("/redoc").status_code == 404
        assert client.get("/openapi.json").status_code == 404
        assert client.get("/api/restaurants").status_code == 200
        health_resp = client.get("/health")
        assert health_resp.status_code == 200
        assert health_resp.json()["database"]["ok"] is True

    # Schema generation still works programmatically for contract checks.
    assert "/health" in prod_app.openapi()["paths"]
    prod_app.dependency_overrides.clear()

    # Explicit opt-in flag restores docs if deliberately enabled.
    opt_in_app = create_app(
        Settings(
            app_env="production",
            expose_api_docs=True,
            cors_allowed_origins="https://twiggy-genie.pages.dev",
            database_url="sqlite:///:memory:",
        )
    )
    with TestClient(opt_in_app) as client:
        assert client.get("/docs").status_code == 200
        assert client.get("/redoc").status_code == 200
        assert client.get("/openapi.json").status_code == 200

    # Wildcard subdomain CORS origins are also rejected in production.
    with pytest.raises(ValueError, match="Wildcard"):
        create_app(Settings(app_env="production", cors_allowed_origins="https://*.pages.dev"))
