"""Unit tests for Phase 7.2 security hardening and Cloud Run container configuration."""

from __future__ import annotations

import logging
from pathlib import Path

import pytest
from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError
from app.core.logging import SecretRedactingFilter, redact_secrets
from app.mcp.context import ToolExecutionContext
from app.mcp.executor import TwiggyMCPExecutor
from app.repositories.user_repository import UserRepository
from app.services.cart_service import CartService
from app.services.order_service import OrderService
from scripts.import_dataset import import_dataset_into_session, load_and_validate_dataset

pytestmark = pytest.mark.unit

PROJECT_ROOT = Path(__file__).resolve().parents[2]


def _seed_v1(session: Session, dataset_dir: Path) -> None:
    restaurants, dishes, _ = load_and_validate_dataset(dataset_dir)
    import_dataset_into_session(session, restaurants, dishes)


# --- Order confirmation ownership tests ---


def test_order_confirm_enforces_user_ownership_and_idempotent_replay_isolation(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    user_repo = UserRepository(sqlite_session)
    alice = user_repo.create(email="alice@example.com", full_name="Alice")
    bob = user_repo.create(email="bob@example.com", full_name="Bob")
    sqlite_session.flush()

    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session)

    cart_svc.add_item("sess-alice", "D0001", quantity=1, user_id=alice.id)
    preview = order_svc.preview_order(
        "sess-alice",
        delivery_address="Indiranagar, Bengaluru",
        user_id=alice.id,
    )

    # Bob cannot confirm Alice's order even with the valid confirmation token.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-alice-1",
            user_confirmed=True,
            user_id=bob.id,
            session_key="sess-bob",
        )

    # Unauthenticated/guest caller cannot confirm Alice's order either.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-alice-1",
            user_confirmed=True,
            user_id=None,
            session_key="sess-guest",
        )

    # Alice confirms successfully and can replay idempotently.
    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-alice-1",
        user_confirmed=True,
        user_id=alice.id,
        session_key="sess-alice",
    )
    assert confirmed.order.status == "confirmed"
    assert confirmed.replayed is False

    replayed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="idem-alice-1",
        user_confirmed=True,
        user_id=alice.id,
        session_key="sess-alice",
    )
    assert replayed.replayed is True
    assert replayed.order.id == confirmed.order.id

    # Bob cannot replay Alice's confirmed order via Alice's idempotency key.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="idem-alice-1",
            user_confirmed=True,
            user_id=bob.id,
            session_key="sess-bob",
        )


def test_guest_order_confirm_enforces_cart_session_ownership(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    cart_svc = CartService(sqlite_session)
    order_svc = OrderService(sqlite_session)

    cart_svc.add_item("guest-a", "D0001", quantity=1)
    preview = order_svc.preview_order(
        "guest-a",
        delivery_address="Koramangala, Bengaluru",
    )
    assert preview.order.user_id is None

    # Different guest session cannot confirm guest-a's order.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="guest-idem-1",
            user_confirmed=True,
            session_key="guest-b",
        )

    # Empty session key fails closed.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="guest-idem-1",
            user_confirmed=True,
            session_key="",
        )

    # Owning guest session succeeds and replays idempotently.
    confirmed = order_svc.confirm_order(
        order_id=preview.order.id,
        confirmation_token=preview.confirmation_token,
        idempotency_key="guest-idem-1",
        user_confirmed=True,
        session_key="guest-a",
    )
    assert confirmed.order.status == "confirmed"
    assert confirmed.replayed is False

    # Different guest session cannot replay via the same idempotency key.
    with pytest.raises(NotFoundError):
        order_svc.confirm_order(
            order_id=preview.order.id,
            confirmation_token=preview.confirmation_token,
            idempotency_key="guest-idem-1",
            user_confirmed=True,
            session_key="guest-b",
        )


def test_mcp_confirm_order_blocks_cross_session_guest_attempt(
    sqlite_session: Session,
    dataset_dir: Path,
) -> None:
    _seed_v1(sqlite_session, dataset_dir)
    ex_a = TwiggyMCPExecutor(
        ToolExecutionContext(session_key="mcp-a", _bound_session=sqlite_session)
    )
    ex_b = TwiggyMCPExecutor(
        ToolExecutionContext(session_key="mcp-b", _bound_session=sqlite_session)
    )

    ex_a.execute_tool("add_to_cart", {"dish_id": "D0001", "quantity": 1})
    prev = ex_a.execute_tool(
        "preview_order",
        {"delivery_address": "Indiranagar, Bengaluru"},
    )
    assert prev["ok"] is True
    order_id = prev["preview"]["order"]["id"]
    token = prev["preview"]["confirmation_token"]

    denied = ex_b.execute_tool(
        "confirm_order",
        {
            "order_id": order_id,
            "confirmation_token": token,
            "idempotency_key": "mcp-cross-idem",
            "user_confirmed": True,
        },
    )
    assert denied["ok"] is False
    assert denied["code"] == "not_found"

    allowed = ex_a.execute_tool(
        "confirm_order",
        {
            "order_id": order_id,
            "confirmation_token": token,
            "idempotency_key": "mcp-cross-idem",
            "user_confirmed": True,
        },
    )
    assert allowed["ok"] is True
    assert allowed["order"]["status"] == "confirmed"


# --- Secret redaction logging tests ---


def test_redact_secrets_masks_urls_keys_headers_and_kv_pairs() -> None:
    samples = [
        (
            "postgresql+psycopg://postgres.ref:SuperSecretPass@aws-0-ap-south-1.pooler.supabase.com:6543/postgres",
            "SuperSecretPass",
        ),
        (
            "postgres://admin:AnotherSecret@localhost:5432/twiggy",
            "AnotherSecret",
        ),
        (
            "Calling OpenAI with key sk-proj-AbCdEfGhIjKlMnOpQrStUvWxYz123456",
            "AbCdEfGhIjKlMnOpQrStUvWxYz123456",
        ),
        (
            "Legacy key sk-1234567890abcdefghijklmnop",
            "1234567890abcdefghijklmnop",
        ),
        (
            "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload.sig",
            "eyJhbGciOiJIUzI1NiJ9.secretpayload.sig",
        ),
        (
            "Authorization: Basic dXNlcjpzZWNyZXRwYXNz",
            "dXNlcjpzZWNyZXRwYXNz",
        ),
        (
            '{"api_key": "top-secret-api-key", "confirmation_token": "tok-secret-999"}',
            "top-secret-api-key",
        ),
    ]
    for raw, secret in samples:
        out = redact_secrets(raw)
        assert secret not in out, f"Secret leaked in: {out}"
        assert "***" in out


def test_secret_redacting_filter_handles_formatted_args_and_tracebacks() -> None:
    filt = SecretRedactingFilter()

    db_url = "postgresql://postgres:DbArgSecret@aws-0-ap-south-1.pooler.supabase.com:6543/postgres"
    openai_key = "sk-proj-FormattedArgSecretKey1234567890"
    bearer = "Bearer super-secret-bearer-token-xyz"

    record = logging.LogRecord(
        name="twiggy.test",
        level=logging.ERROR,
        pathname=__file__,
        lineno=1,
        msg="Failed url=%s key=%s auth=%s",
        args=(db_url, openai_key, bearer),
        exc_info=None,
    )
    assert filt.filter(record) is True
    rendered = record.getMessage()
    assert "DbArgSecret" not in rendered
    assert "FormattedArgSecretKey1234567890" not in rendered
    assert "super-secret-bearer-token-xyz" not in rendered
    assert "sk-***" in rendered
    assert "Bearer ***" in rendered
    assert record.args is None

    # Traceback redaction.
    try:
        raise RuntimeError(f"boom {db_url} {openai_key}")
    except RuntimeError:
        import sys

        exc_record = logging.LogRecord(
            name="twiggy.test",
            level=logging.ERROR,
            pathname=__file__,
            lineno=1,
            msg="Unhandled error",
            args=(),
            exc_info=sys.exc_info(),
        )
    assert filt.filter(exc_record) is True
    assert exc_record.exc_text is not None
    assert "DbArgSecret" not in exc_record.exc_text
    assert "FormattedArgSecretKey1234567890" not in exc_record.exc_text


# --- Cloud Run container / runtime config tests ---


def test_cloud_run_container_files_meet_security_and_runtime_requirements() -> None:
    python_version = (PROJECT_ROOT / ".python-version").read_text(encoding="utf-8").strip()
    assert python_version == "3.12"

    dockerfile = (PROJECT_ROOT / "Dockerfile").read_text(encoding="utf-8")
    active_lines = "\n".join(
        line
        for line in dockerfile.splitlines()
        if line.strip() and not line.strip().startswith("#")
    )
    assert "FROM python:3.12-slim" in active_lines
    assert "requirements.lock" in active_lines
    assert "--require-hashes" in active_lines
    assert "--no-deps" in active_lines
    assert "--host 0.0.0.0" in active_lines
    assert "${PORT" in active_lines
    assert "--workers 1" in active_lines
    assert "--reload" not in active_lines
    assert "USER appuser" in active_lines
    assert "COPY .env" not in active_lines
    assert "OPENAI_API_KEY=" not in active_lines
    assert "DATABASE_URL=" not in active_lines

    dockerignore_lines = {
        line.strip()
        for line in (PROJECT_ROOT / ".dockerignore").read_text(encoding="utf-8").splitlines()
        if line.strip() and not line.strip().startswith("#")
    }
    for required in (".env", ".env.*", ".git", ".venv", "tests", "data", "*.zip"):
        assert required in dockerignore_lines, f"Missing '{required}' in .dockerignore"
