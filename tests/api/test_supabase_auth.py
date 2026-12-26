"""Security tests for Supabase ES256 JWT verification & strict user/guest isolation."""

from __future__ import annotations

import time
import uuid
from collections.abc import Generator
from pathlib import Path
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec
from fastapi.testclient import TestClient
from sqlalchemy.orm import Session

from app.agent.state import InMemoryConversationStore
from app.api.deps import get_conversation_store, get_jwt_verifier, get_llm_provider
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings
from app.db.session import get_db
from app.main import create_app
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.api

TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
TEST_AUDIENCE = "authenticated"


class _StaticES256Verifier(SupabaseJWTVerifier):
    """Verifies real ES256 signatures against an ephemeral in-memory EC public key."""

    def __init__(
        self,
        public_key: Any,
        *,
        issuer: str = TEST_ISSUER,
        audience: str = TEST_AUDIENCE,
    ) -> None:
        super().__init__(jwks_url=None, issuer=issuer, audience=audience, leeway_seconds=0)
        self._public_key = public_key

    def _decode_claims(self, token: str) -> dict[str, Any]:
        from jwt.exceptions import ExpiredSignatureError, InvalidTokenError

        from app.core.exceptions import AuthenticationError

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


def _make_token(
    private_key: Any,
    sub: uuid.UUID,
    *,
    email: str | None = None,
    is_anonymous: bool = False,
    exp_offset: int = 3600,
    iss: str = TEST_ISSUER,
    aud: str = TEST_AUDIENCE,
) -> str:
    now = int(time.time())
    payload: dict[str, Any] = {
        "sub": str(sub),
        "aud": aud,
        "iss": iss,
        "iat": now,
        "exp": now + exp_offset,
        "role": "authenticated",
        "is_anonymous": is_anonymous,
    }
    if email is not None:
        payload["email"] = email
    return jwt.encode(payload, private_key, algorithm="ES256")


@pytest.fixture()
def auth_env(
    sqlite_session: Session,
    dataset_dir: Path,
) -> Generator[tuple[TestClient, Any, Any], None, None]:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(sqlite_session, restaurants, dishes)

    private_key = ec.generate_private_key(ec.SECP256R1())
    other_private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = _StaticES256Verifier(private_key.public_key())

    app = create_app(
        Settings(
            app_env="test",
            cors_allowed_origins="http://localhost:5173",
            database_url="sqlite:///:memory:",
            supabase_url="https://example-project.supabase.co",
        )
    )
    app.dependency_overrides[get_db] = lambda: (yield sqlite_session)
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_llm_provider] = lambda: None
    app.dependency_overrides[get_conversation_store] = InMemoryConversationStore

    with TestClient(app) as client:
        yield client, private_key, other_private_key
    app.dependency_overrides.clear()


def test_public_endpoints_do_not_require_auth(auth_env: tuple[TestClient, Any, Any]) -> None:
    client, _, _ = auth_env
    assert client.get("/health").status_code == 200
    assert client.get("/api/restaurants").status_code == 200
    assert client.get("/api/dishes").status_code == 200


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("GET", "/api/users/me/profile", None),
        ("PUT", "/api/users/me/profile", {"diet_type": "veg", "allergens": []}),
        ("GET", "/api/cart", None),
        ("POST", "/api/cart/items", {"dish_id": "D0001", "quantity": 1}),
        ("GET", "/api/orders", None),
        ("POST", "/api/orders/preview", {"delivery_address": "Indiranagar, Bengaluru"}),
        ("POST", "/api/chat", {"message": "hello"}),
    ],
)
def test_missing_token_rejected(
    auth_env: tuple[TestClient, Any, Any],
    method: str,
    path: str,
    body: dict[str, Any] | None,
) -> None:
    client, _, _ = auth_env
    resp = client.request(method, path, json=body)
    assert resp.status_code == 401
    assert resp.json()["code"] == "authentication_required"


def test_invalid_expired_and_wrong_claim_tokens_rejected(
    auth_env: tuple[TestClient, Any, Any],
) -> None:
    client, private_key, wrong_key = auth_env
    uid = uuid.uuid4()

    # Wrong signature
    bad_sig = _make_token(wrong_key, uid)
    r = client.get("/api/users/me/profile", headers={"Authorization": f"Bearer {bad_sig}"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"

    # Expired token
    expired = _make_token(private_key, uid, exp_offset=-60)
    r = client.get("/api/users/me/profile", headers={"Authorization": f"Bearer {expired}"})
    assert r.status_code == 401 and r.json()["code"] == "token_expired"

    # Wrong issuer
    wrong_iss = _make_token(private_key, uid, iss="https://evil.example/auth/v1")
    r = client.get("/api/users/me/profile", headers={"Authorization": f"Bearer {wrong_iss}"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"

    # Wrong audience
    wrong_aud = _make_token(private_key, uid, aud="other-app")
    r = client.get("/api/users/me/profile", headers={"Authorization": f"Bearer {wrong_aud}"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_token"

    # alg: none
    none_tok = jwt.encode(
        {"sub": str(uid), "aud": TEST_AUDIENCE, "iss": TEST_ISSUER, "exp": int(time.time()) + 60},
        key="",
        algorithm="none",
    )
    r = client.get("/api/users/me/profile", headers={"Authorization": f"Bearer {none_tok}"})
    assert r.status_code == 401

    # Malformed header
    r = client.get("/api/users/me/profile", headers={"Authorization": "Basic abc123"})
    assert r.status_code == 401 and r.json()["code"] == "invalid_authorization_header"


def test_x_user_id_spoofing_rejected(auth_env: tuple[TestClient, Any, Any]) -> None:
    client, private_key, _ = auth_env
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()

    # Without token -> 401 even when X-User-Id supplied
    r = client.get("/api/users/me/profile", headers={"X-User-Id": str(user_a)})
    assert r.status_code == 401

    # With User A token + User B X-User-Id -> 403
    tok_a = _make_token(private_key, user_a, email="a@example.com")
    r = client.get(
        "/api/users/me/profile",
        headers={"Authorization": f"Bearer {tok_a}", "X-User-Id": str(user_b)},
    )
    assert r.status_code == 403
    assert r.json()["code"] == "header_identity_rejected"


def test_profile_cart_order_and_session_spoofing_isolation(
    auth_env: tuple[TestClient, Any, Any],
) -> None:
    client, private_key, _ = auth_env
    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    tok_a = _make_token(private_key, user_a, email="alice@example.com")
    tok_b = _make_token(private_key, user_b, email="bob@example.com")
    hdr_a = {"Authorization": f"Bearer {tok_a}"}
    hdr_b = {"Authorization": f"Bearer {tok_b}", "X-Session-Id": f"supabase:{user_a}"}

    # User A saves strict peanut allergy & veg profile
    pa = client.put(
        "/api/users/me/profile",
        headers=hdr_a,
        json={
            "full_name": "Alice",
            "diet_type": "veg",
            "allergens": [{"allergen": "peanut", "severity": "strict"}],
        },
    )
    assert pa.status_code == 200
    assert pa.json()["id"] == str(user_a)

    # User B spoofing X-Session-Id of User A still sees ONLY User B's isolated profile
    pb = client.get("/api/users/me/profile", headers=hdr_b)
    assert pb.status_code == 200
    assert pb.json()["id"] == str(user_b)
    assert pb.json()["full_name"] is None
    assert pb.json()["allergen_preferences"] == []

    # User A adds a safe veg dish to cart and confirms an order
    menu = client.get(
        "/api/restaurants/R001/menu",
        params={"diet_type": "veg", "allergens": "peanut"},
    )
    dish_id = menu.json()["items"][0]["id"]

    ca = client.post("/api/cart/items", headers=hdr_a, json={"dish_id": dish_id, "quantity": 1})
    assert ca.status_code == 201 and ca.json()["item_count"] == 1
    cart_item_id = ca.json()["cart"]["items"][0]["id"]

    # User B cannot see or mutate User A's cart item
    cb = client.get("/api/cart", headers=hdr_b)
    assert cb.status_code == 200 and cb.json()["item_count"] == 0
    del_attempt = client.delete(f"/api/cart/items/{cart_item_id}", headers=hdr_b)
    assert del_attempt.status_code == 404

    # User A previews and confirms order
    prev = client.post(
        "/api/orders/preview",
        headers=hdr_a,
        json={"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert prev.status_code == 200
    order_id = prev.json()["order"]["id"]
    token = prev.json()["confirmation_token"]

    # User B cannot view or confirm User A's order
    assert client.get(f"/api/orders/{order_id}", headers=hdr_b).status_code == 404
    confirm_b = client.post(
        "/api/orders/confirm",
        headers={**hdr_b, "Idempotency-Key": "steal-attempt-1"},
        json={
            "order_id": order_id,
            "confirmation_token": token,
            "user_confirmed": True,
            "high_value_confirmed": True,
        },
    )
    assert confirm_b.status_code == 404

    # User A confirms their own order
    confirm_a = client.post(
        "/api/orders/confirm",
        headers={**hdr_a, "Idempotency-Key": "alice-confirm-1"},
        json={
            "order_id": order_id,
            "confirmation_token": token,
            "user_confirmed": True,
            "high_value_confirmed": bool(prev.json()["requires_high_value_confirmation"]),
        },
    )
    assert confirm_a.status_code == 200
    assert confirm_a.json()["order"]["status"] == "confirmed"

    # User B order list remains empty; User A sees 1 order
    assert client.get("/api/orders", headers=hdr_b).json()["total"] == 0
    assert client.get("/api/orders", headers=hdr_a).json()["total"] == 1


def test_anonymous_guest_isolation_and_upgrade_preserves_cart(
    auth_env: tuple[TestClient, Any, Any],
) -> None:
    client, private_key, _ = auth_env
    guest_1 = uuid.uuid4()
    guest_2 = uuid.uuid4()

    g1_tok = _make_token(private_key, guest_1, is_anonymous=True)
    g2_tok = _make_token(private_key, guest_2, is_anonymous=True)
    g1_hdr = {"Authorization": f"Bearer {g1_tok}"}
    g2_hdr = {"Authorization": f"Bearer {g2_tok}"}

    # Guest 1 sets profile + adds dish
    client.put(
        "/api/users/me/profile",
        headers=g1_hdr,
        json={"full_name": "Guest One", "diet_type": "jain", "allergens": []},
    )
    menu = client.get("/api/restaurants/R001/menu", params={"diet_type": "jain"})
    dish_id = menu.json()["items"][0]["id"]
    added = client.post("/api/cart/items", headers=g1_hdr, json={"dish_id": dish_id, "quantity": 2})
    assert added.status_code == 201 and added.json()["item_count"] == 2

    # Guest 2 is completely isolated
    assert client.get("/api/cart", headers=g2_hdr).json()["item_count"] == 0
    assert client.get("/api/users/me/profile", headers=g2_hdr).json()["full_name"] is None

    # Guest 1 upgrades via Supabase Auth updateUser (same sub UUID, is_anonymous=False, email set)
    upgraded_tok = _make_token(
        private_key,
        guest_1,
        email="upgraded@example.com",
        is_anonymous=False,
    )
    up_hdr = {"Authorization": f"Bearer {upgraded_tok}"}
    prof = client.get("/api/users/me/profile", headers=up_hdr)
    assert prof.status_code == 200
    assert prof.json()["id"] == str(guest_1)
    assert prof.json()["email"] == "upgraded@example.com"
    assert prof.json()["full_name"] == "Guest One"
    assert prof.json()["dietary_profile"]["diet_type"] == "jain"

    # Cart contents are preserved verbatim!
    cart = client.get("/api/cart", headers=up_hdr)
    assert cart.status_code == 200
    assert cart.json()["item_count"] == 2
    assert cart.json()["cart"]["items"][0]["dish_id"] == dish_id


def test_user_can_place_second_order_with_fresh_active_cart(
    auth_env: tuple[TestClient, Any, Any],
) -> None:
    """After checkout, the old cart is archived (never deleted) and a fresh active cart is used."""
    client, private_key, _ = auth_env
    user_id = uuid.uuid4()
    tok = _make_token(private_key, user_id, email="repeat@example.com")
    hdr = {"Authorization": f"Bearer {tok}"}

    menu = client.get("/api/restaurants/R001/menu", params={"diet_type": "veg"})
    dish_id = menu.json()["items"][0]["id"]

    # First order
    c1 = client.post("/api/cart/items", headers=hdr, json={"dish_id": dish_id, "quantity": 1})
    assert c1.status_code == 201
    cart1_id = c1.json()["cart"]["id"]

    p1 = client.post(
        "/api/orders/preview",
        headers=hdr,
        json={"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert p1.status_code == 200
    cf1 = client.post(
        "/api/orders/confirm",
        headers={**hdr, "Idempotency-Key": "repeat-order-1"},
        json={
            "order_id": p1.json()["order"]["id"],
            "confirmation_token": p1.json()["confirmation_token"],
            "user_confirmed": True,
            "high_value_confirmed": bool(p1.json()["requires_high_value_confirmation"]),
        },
    )
    assert cf1.status_code == 200
    order1_id = cf1.json()["order"]["id"]

    # Cart is now empty and backed by a fresh active cart row
    c_after = client.get("/api/cart", headers=hdr)
    assert c_after.status_code == 200
    assert c_after.json()["item_count"] == 0
    assert c_after.json()["cart"]["status"] == "active"
    assert c_after.json()["cart"]["id"] != cart1_id

    # Second order succeeds cleanly
    c2 = client.post("/api/cart/items", headers=hdr, json={"dish_id": dish_id, "quantity": 2})
    assert c2.status_code == 201 and c2.json()["item_count"] == 2
    cart2_id = c2.json()["cart"]["id"]
    assert cart2_id != cart1_id

    p2 = client.post(
        "/api/orders/preview",
        headers=hdr,
        json={"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert p2.status_code == 200
    cf2 = client.post(
        "/api/orders/confirm",
        headers={**hdr, "Idempotency-Key": "repeat-order-2"},
        json={
            "order_id": p2.json()["order"]["id"],
            "confirmation_token": p2.json()["confirmation_token"],
            "user_confirmed": True,
            "high_value_confirmed": bool(p2.json()["requires_high_value_confirmation"]),
        },
    )
    assert cf2.status_code == 200
    order2_id = cf2.json()["order"]["id"]
    assert order2_id != order1_id

    # Both historical orders are preserved and accessible
    history = client.get("/api/orders", headers=hdr)
    assert history.status_code == 200
    assert history.json()["total"] == 2
    returned_ids = {o["id"] for o in history.json()["items"]}
    assert {order1_id, order2_id} == returned_ids
    assert client.get(f"/api/orders/{order1_id}", headers=hdr).status_code == 200
    assert client.get(f"/api/orders/{order2_id}", headers=hdr).status_code == 200
    # Replay of first order still works cleanly
    replay1 = client.post(
        "/api/orders/confirm",
        headers={**hdr, "Idempotency-Key": "repeat-order-1"},
        json={
            "order_id": order1_id,
            "confirmation_token": p1.json()["confirmation_token"],
            "user_confirmed": True,
            "high_value_confirmed": bool(p1.json()["requires_high_value_confirmation"]),
        },
    )
    assert replay1.status_code == 200 and replay1.json()["replayed"] is True
