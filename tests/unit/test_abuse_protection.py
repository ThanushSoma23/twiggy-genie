"""Tests for Phase 2A API rate limiting and bounded conversation storage."""

from __future__ import annotations

import threading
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
from app.api.deps import (
    get_conversation_store,
    get_jwt_verifier,
    get_llm_provider,
    get_rate_limiter,
)
from app.core.auth import SupabaseJWTVerifier
from app.core.config import Settings, clear_settings_cache
from app.core.rate_limit import SlidingWindowRateLimiter
from app.db.session import get_db
from app.main import create_app
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

_TEST_ISSUER = "https://example-project.supabase.co/auth/v1"
_TEST_AUDIENCE = "authenticated"


class _FakeClock:
    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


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
        return dict(
            jwt.decode(
                token,
                self._public_key,
                algorithms=["ES256"],
                issuer=self.issuer,
                audience=self.audience,
            )
        )


def _bearer(private_key: Any, uid: uuid.UUID) -> dict[str, str]:
    now = int(time.time())
    tok = jwt.encode(
        {
            "sub": str(uid),
            "aud": _TEST_AUDIENCE,
            "iss": _TEST_ISSUER,
            "iat": now,
            "exp": now + 3600,
            "role": "authenticated",
            "is_anonymous": False,
        },
        private_key,
        algorithm="ES256",
    )
    return {"Authorization": f"Bearer {tok}"}


def test_sliding_window_limiter_window_expiry_and_lru_cap() -> None:
    clock = _FakeClock()
    limiter = SlidingWindowRateLimiter(max_keys=2, clock=clock)

    assert limiter.check("u1", limit=2, window_seconds=60).allowed is True
    assert limiter.check("u1", limit=2, window_seconds=60).allowed is True
    blocked = limiter.check("u1", limit=2, window_seconds=60)
    assert blocked.allowed is False
    assert blocked.retry_after_seconds == 60
    assert blocked.remaining == 0

    # Advancing past window resets bucket.
    clock.advance(61)
    assert limiter.check("u1", limit=2, window_seconds=60).allowed is True

    # Max keys cap evicts least recently used key.
    assert limiter.check("u2", limit=5, window_seconds=60).allowed is True
    assert limiter.check("u3", limit=5, window_seconds=60).allowed is True
    assert limiter.key_count() == 2


def test_sliding_window_limiter_thread_safety() -> None:
    limiter = SlidingWindowRateLimiter(max_keys=100)
    allowed_count = 0
    rejected_count = 0
    lock = threading.Lock()

    def _worker() -> None:
        nonlocal allowed_count, rejected_count
        decision = limiter.check("shared-user", limit=10, window_seconds=60)
        with lock:
            if decision.allowed:
                allowed_count += 1
            else:
                rejected_count += 1

    threads = [threading.Thread(target=_worker) for _ in range(30)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert allowed_count == 10
    assert rejected_count == 20


def test_conversation_store_ttl_max_count_and_max_messages() -> None:
    clock = _FakeClock()
    store = InMemoryConversationStore(
        ttl_seconds=300,
        max_conversations=2,
        max_messages=4,
        clock=clock,
    )

    c1 = store.get_or_create("s1", "conv-1")
    for idx in range(6):
        c1.add_message("user", f"msg-{idx}")
    assert len(c1.history) == 4
    assert [m.content for m in c1.history] == ["msg-2", "msg-3", "msg-4", "msg-5"]

    clock.advance(10)
    c2 = store.get_or_create("s2", "conv-2")
    c2.add_message("user", "hello")
    assert store.count() == 2

    # Touch c1 so c2 becomes LRU, then insert c3 -> c2 evicted, c1 preserved.
    clock.advance(10)
    assert store.get_or_create("s1", "conv-1") is c1
    store.get_or_create("s3", "conv-3")
    assert store.count() == 2
    assert store.get_or_create("s1", "conv-1") is c1

    # Advance past TTL -> all entries expire cleanly.
    clock.advance(301)
    assert store.prune_expired() == 2
    assert store.count() == 0
    fresh = store.get_or_create("s1", "conv-1")
    assert fresh is not c1
    assert fresh.history == []


def test_conversation_store_thread_safety() -> None:
    store = InMemoryConversationStore(ttl_seconds=300, max_conversations=10, max_messages=6)
    errors: list[Exception] = []

    def _worker(tid: int) -> None:
        try:
            for i in range(25):
                state = store.get_or_create(f"s-{tid % 12}", f"c-{i % 4}")
                state.add_message("user", f"{tid}-{i}")
        except Exception as exc:  # pragma: no cover
            errors.append(exc)

    threads = [threading.Thread(target=_worker, args=(idx,)) for idx in range(16)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    assert store.count() <= 10


def test_chat_and_write_rate_limits_isolated_by_verified_user(
    sqlite_session: Session,
    dataset_dir: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(sqlite_session, restaurants, dishes)

    monkeypatch.setenv("RATE_LIMIT_ENABLED", "true")
    monkeypatch.setenv("RATE_LIMIT_CHAT_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_WRITE_PER_WINDOW", "2")
    monkeypatch.setenv("RATE_LIMIT_WINDOW_SECONDS", "60")
    clear_settings_cache()

    private_key = ec.generate_private_key(ec.SECP256R1())
    verifier = _StaticES256Verifier(private_key.public_key())
    clock = _FakeClock()
    limiter = SlidingWindowRateLimiter(max_keys=100, clock=clock)
    store = InMemoryConversationStore(ttl_seconds=300, max_conversations=50, max_messages=6)

    app = create_app(
        Settings(
            app_env="test",
            database_url="sqlite:///:memory:",
            supabase_url="https://example-project.supabase.co",
        )
    )

    def _db() -> Generator[Session, None, None]:
        yield sqlite_session

    app.dependency_overrides[get_db] = _db
    app.dependency_overrides[get_jwt_verifier] = lambda: verifier
    app.dependency_overrides[get_rate_limiter] = lambda: limiter
    app.dependency_overrides[get_llm_provider] = lambda: None
    app.dependency_overrides[get_conversation_store] = lambda: store

    user_a = uuid.uuid4()
    user_b = uuid.uuid4()
    hdr_a = _bearer(private_key, user_a)
    hdr_b = _bearer(private_key, user_b)

    try:
        with TestClient(app) as client:
            # Unauthenticated request rejected with 401 before consuming rate limit.
            assert client.post("/api/chat", json={"message": "hi"}).status_code == 401

            # Normal requests below limit succeed for User A.
            r1 = client.post("/api/chat", headers=hdr_a, json={"message": "veg dinner"})
            r2 = client.post(
                "/api/chat",
                headers={**hdr_a, "X-Session-Id": "spoof-other"},
                json={"message": "under 300"},
            )
            assert r1.status_code == 200
            assert r2.status_code == 200

            # 3rd chat request hits 429 with Retry-After and consistent envelope.
            r3 = client.post("/api/chat", headers=hdr_a, json={"message": "one more"})
            assert r3.status_code == 429
            assert r3.json()["code"] == "chat_rate_limit_exceeded"
            assert int(r3.headers["Retry-After"]) >= 1
            assert r3.json()["details"]["limit"] == 2

            # User B has an isolated bucket and is NOT affected by User A's 429.
            rb = client.post("/api/chat", headers=hdr_b, json={"message": "veg dinner"})
            assert rb.status_code == 200

            # Sensitive write endpoint rate limit (PUT profile).
            w1 = client.put("/api/users/me/profile", headers=hdr_a, json={"diet_type": "veg"})
            w2 = client.put("/api/users/me/profile", headers=hdr_a, json={"diet_type": "veg"})
            w3 = client.put("/api/users/me/profile", headers=hdr_a, json={"diet_type": "veg"})
            assert w1.status_code == 200 and w2.status_code == 200
            assert w3.status_code == 429
            assert w3.json()["code"] == "rate_limit_exceeded"
            assert int(w3.headers["Retry-After"]) >= 1

            # Advancing window restores User A's access.
            clock.advance(61)
            r4 = client.post("/api/chat", headers=hdr_a, json={"message": "hello again"})
            assert r4.status_code == 200
    finally:
        app.dependency_overrides.clear()
        clear_settings_cache()
