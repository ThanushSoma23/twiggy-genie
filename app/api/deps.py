"""FastAPI dependencies for DB sessions, Supabase Auth JWT verification, and services."""

from __future__ import annotations

import uuid
from collections.abc import Sequence

from fastapi import Depends, Header
from sqlalchemy.orm import Session

from app.agent.provider import LLMProvider, OpenAIProvider
from app.agent.state import InMemoryConversationStore
from app.core.auth import AuthenticatedIdentity, SupabaseJWTVerifier, extract_bearer_token
from app.core.config import get_settings
from app.core.exceptions import ForbiddenError, RateLimitExceededError, ValidationError
from app.core.rate_limit import RateLimiter, SlidingWindowRateLimiter
from app.db.session import get_db
from app.models.user import User
from app.repositories.user_repository import UserRepository
from app.schemas.common import DietType
from app.services.cart_service import CartService
from app.services.dish_service import DishService
from app.services.order_service import OrderService
from app.services.restaurant_service import RestaurantService
from app.services.safety_service import SafetyService, normalize_allergens

_JWT_VERIFIER: SupabaseJWTVerifier | None = None


def get_jwt_verifier() -> SupabaseJWTVerifier:
    """Return the process-scoped SupabaseJWTVerifier (overridable in tests)."""
    global _JWT_VERIFIER
    if _JWT_VERIFIER is None:
        _JWT_VERIFIER = SupabaseJWTVerifier.from_settings()
    return _JWT_VERIFIER


def reset_jwt_verifier_cache() -> None:
    """Reset the cached JWT verifier (useful in tests)."""
    global _JWT_VERIFIER
    _JWT_VERIFIER = None


def get_verified_identity(
    authorization: str | None = Header(default=None, alias="Authorization"),
    x_user_id: str | None = Header(default=None, alias="X-User-Id"),
    verifier: SupabaseJWTVerifier = Depends(get_jwt_verifier),
) -> AuthenticatedIdentity:
    """Verify Supabase Bearer JWT and reject spoofed `X-User-Id` headers."""
    token = extract_bearer_token(authorization)
    identity = verifier.verify(token)

    if x_user_id is not None and x_user_id.strip():
        try:
            claimed_uuid = uuid.UUID(x_user_id.strip())
        except ValueError as exc:
            raise ValidationError(
                "X-User-Id header is not trusted and must not be used for identity.",
                code="header_identity_rejected",
            ) from exc
        if claimed_uuid != identity.user_id:
            raise ForbiddenError(
                "Caller-supplied X-User-Id does not match the authenticated token subject.",
                code="header_identity_rejected",
            )

    return identity


def get_authenticated_user(
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    session: Session = Depends(get_db),
) -> User:
    """Load or lazily create the application User row keyed by verified Supabase `sub` UUID.

    Supports seamless anonymous-to-registered account conversion because Supabase Auth
    preserves the exact same `user.id` (`sub`) when an anonymous user links an email/password.
    """
    repo = UserRepository(session)
    user = repo.get_by_id(identity.user_id)
    if user is None:
        initial_email = identity.email if not identity.is_anonymous else None
        if initial_email:
            existing_by_email = repo.get_by_email(initial_email)
            if existing_by_email is not None and existing_by_email.id != identity.user_id:
                initial_email = None
        user = User(
            id=identity.user_id,
            email=initial_email,
            is_active=True,
        )
        session.add(user)
        session.commit()
        loaded = repo.get_by_id(user.id)
        assert loaded is not None
        return loaded

    # Sync verified email after anonymous -> registered account upgrade.
    if not identity.is_anonymous and identity.email and user.email != identity.email:
        conflict = repo.get_by_email(identity.email)
        if conflict is None or conflict.id == user.id:
            user.email = identity.email
            session.commit()
            loaded = repo.get_by_id(user.id)
            assert loaded is not None
            return loaded

    return user


def merge_safety_constraints(
    user: User | None,
    *,
    requested_diet: DietType | None,
    requested_allergens: Sequence[str] | None,
) -> tuple[DietType | str | None, list[str]]:
    """Merge saved user dietary/allergen preferences with explicit request constraints.

    Saved allergen exclusions are ALWAYS unioned with request exclusions so a caller
    cannot accidentally drop a declared allergy during cart or order mutations.
    """
    saved_allergens: list[str] = []
    saved_diet: str | None = None
    if user is not None:
        if user.dietary_profile is not None:
            saved_diet = user.dietary_profile.diet_type
        saved_allergens = [pref.allergen for pref in user.allergen_preferences]

    merged_allergens = normalize_allergens(
        [*saved_allergens, *(requested_allergens or [])]
    )
    effective_diet: DietType | str | None = (
        requested_diet if requested_diet is not None else saved_diet
    )
    return effective_diet, merged_allergens


def parse_allergen_query(allergens: list[str] | None) -> list[str]:
    """Accept repeatable (`?allergens=peanut&allergens=dairy`) or comma-separated values."""
    if not allergens:
        return []
    parts: list[str] = []
    for entry in allergens:
        parts.extend(piece.strip() for piece in entry.split(",") if piece.strip())
    return normalize_allergens(parts)


def get_safety_service() -> SafetyService:
    return SafetyService()


def get_restaurant_service(session: Session = Depends(get_db)) -> RestaurantService:
    return RestaurantService(session)


def get_dish_service(
    session: Session = Depends(get_db),
    safety_service: SafetyService = Depends(get_safety_service),
) -> DishService:
    return DishService(session, safety_service=safety_service)


def get_cart_service(
    session: Session = Depends(get_db),
    safety_service: SafetyService = Depends(get_safety_service),
) -> CartService:
    return CartService(session, safety_service=safety_service)


def get_order_service(
    session: Session = Depends(get_db),
    safety_service: SafetyService = Depends(get_safety_service),
) -> OrderService:
    return OrderService(session, safety_service=safety_service)


_CONVERSATION_STORE: InMemoryConversationStore | None = None
_RATE_LIMITER: RateLimiter | None = None


def get_conversation_store() -> InMemoryConversationStore:
    """Return the process-scoped bounded conversation store (overridable in tests)."""
    global _CONVERSATION_STORE
    if _CONVERSATION_STORE is None:
        settings = get_settings()
        _CONVERSATION_STORE = InMemoryConversationStore(
            ttl_seconds=settings.conversation_ttl_seconds,
            max_conversations=settings.conversation_max_count,
            max_messages=settings.conversation_max_messages,
        )
    return _CONVERSATION_STORE


def get_rate_limiter() -> RateLimiter:
    """Return the process-scoped rate limiter (overridable in tests or with Redis)."""
    global _RATE_LIMITER
    if _RATE_LIMITER is None:
        settings = get_settings()
        _RATE_LIMITER = SlidingWindowRateLimiter(max_keys=settings.rate_limit_max_keys)
    return _RATE_LIMITER


def rate_limit_chat(
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> None:
    """Enforce per-user rate limiting on POST /api/chat (never trusts X-User-Id/X-Session-Id)."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    decision = limiter.check(
        f"chat:user:{identity.user_id}",
        limit=settings.rate_limit_chat_per_window,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not decision.allowed:
        raise RateLimitExceededError(
            "Too many Genie AI chat requests. Please wait a moment and try again.",
            retry_after_seconds=decision.retry_after_seconds,
            limit=decision.limit,
            window_seconds=decision.window_seconds,
            code="chat_rate_limit_exceeded",
        )


def rate_limit_write(
    identity: AuthenticatedIdentity = Depends(get_verified_identity),
    limiter: RateLimiter = Depends(get_rate_limiter),
) -> None:
    """Enforce per-user rate limiting on sensitive write endpoints."""
    settings = get_settings()
    if not settings.rate_limit_enabled:
        return
    decision = limiter.check(
        f"write:user:{identity.user_id}",
        limit=settings.rate_limit_write_per_window,
        window_seconds=settings.rate_limit_window_seconds,
    )
    if not decision.allowed:
        raise RateLimitExceededError(
            "Too many requests. Please slow down and try again shortly.",
            retry_after_seconds=decision.retry_after_seconds,
            limit=decision.limit,
            window_seconds=decision.window_seconds,
        )


def get_llm_provider() -> LLMProvider | None:
    """Return the configured LLMProvider when credentials exist, else None."""
    settings = get_settings()
    if settings.llm_provider.strip().lower() == "openai":
        provider = OpenAIProvider()
        return provider if provider.is_available() else None
    return None
