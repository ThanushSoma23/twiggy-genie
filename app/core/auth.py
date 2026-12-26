"""Supabase Auth JWT verification using asymmetric JWKS (ES256/RS256).

Security invariants:
- Never trusts caller-supplied `X-User-Id` or unsigned `X-Session-Id` headers.
- Never falls back to `alg: none` or unverified decoding.
- Strictly validates signature, issuer (`iss`), audience (`aud`), expiration (`exp`),
  and subject UUID (`sub`).
- Never uses user-editable `user_metadata` for authorization decisions.
- Derives the canonical server-side session key strictly from the verified user UUID.
"""

from __future__ import annotations

import logging
import uuid
from dataclasses import dataclass
from typing import Any

import jwt
from jwt import PyJWKClient
from jwt.exceptions import ExpiredSignatureError, InvalidTokenError, PyJWKClientError
from jwt.types import Options

from app.core.config import Settings, get_settings
from app.core.exceptions import AuthenticationError

logger = logging.getLogger(__name__)

_ASYMMETRIC_ALGORITHMS = ("ES256", "RS256")
_LEGACY_SYMMETRIC_ALGORITHMS = ("HS256",)


@dataclass(frozen=True)
class AuthenticatedIdentity:
    """Verified caller identity extracted from a Supabase Auth access token."""

    user_id: uuid.UUID
    email: str | None
    is_anonymous: bool
    role: str
    session_id: str | None
    claims: dict[str, Any]

    @property
    def session_key(self) -> str:
        """Server-derived cart/chat ownership key bound exclusively to verified user_id."""
        return f"supabase:{self.user_id}"


def extract_bearer_token(authorization: str | None) -> str:
    """Extract a Bearer token from the Authorization header or raise 401."""
    if not authorization or not authorization.strip():
        raise AuthenticationError(
            "Authentication required. Provide a valid 'Authorization: Bearer <token>' header.",
            code="authentication_required",
        )
    parts = authorization.strip().split()
    if len(parts) != 2 or parts[0].lower() != "bearer" or not parts[1]:
        raise AuthenticationError(
            "Malformed Authorization header. Expected 'Bearer <token>'.",
            code="invalid_authorization_header",
        )
    return parts[1]


class SupabaseJWTVerifier:
    """Verifies Supabase Auth access tokens via JWKS (or optional legacy HS256 secret)."""

    def __init__(
        self,
        *,
        jwks_url: str | None = None,
        issuer: str | None = None,
        audience: str = "authenticated",
        jwt_secret: str | None = None,
        leeway_seconds: int = 10,
        jwks_cache_lifespan: int = 300,
    ) -> None:
        self.jwks_url = jwks_url
        self.issuer = issuer.rstrip("/") if issuer else None
        self.audience = audience
        self.jwt_secret = jwt_secret or None
        self.leeway_seconds = leeway_seconds
        self._jwks_client: PyJWKClient | None = (
            PyJWKClient(jwks_url, cache_keys=True, lifespan=jwks_cache_lifespan, timeout=10)
            if jwks_url
            else None
        )

    @classmethod
    def from_settings(cls, settings: Settings | None = None) -> SupabaseJWTVerifier:
        cfg = settings or get_settings()
        return cls(
            jwks_url=cfg.resolved_supabase_jwks_url,
            issuer=cfg.resolved_supabase_issuer,
            audience=cfg.supabase_jwt_audience,
            jwt_secret=cfg.supabase_jwt_secret,
            leeway_seconds=cfg.auth_jwt_leeway_seconds,
        )

    def _decode_claims(self, token: str) -> dict[str, Any]:
        if not self.issuer:
            logger.error("Supabase JWT issuer is not configured (set SUPABASE_URL).")
            raise AuthenticationError(
                "Authentication service is not configured.",
                code="auth_not_configured",
            )

        try:
            header = jwt.get_unverified_header(token)
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc

        alg = str(header.get("alg", "")).upper()
        if not alg or alg == "NONE":
            raise AuthenticationError("Invalid authentication token.", code="invalid_token")

        decode_options: Options = {
            "require": ["sub", "exp", "iss", "aud"],
            "verify_signature": True,
            "verify_exp": True,
            "verify_iss": True,
            "verify_aud": True,
        }

        try:
            if alg in _ASYMMETRIC_ALGORITHMS:
                if self._jwks_client is None:
                    raise AuthenticationError(
                        "Authentication service is not configured.",
                        code="auth_not_configured",
                    )
                signing_key = self._jwks_client.get_signing_key_from_jwt(token)
                claims = jwt.decode(
                    token,
                    signing_key.key,
                    algorithms=list(_ASYMMETRIC_ALGORITHMS),
                    issuer=self.issuer,
                    audience=self.audience,
                    leeway=self.leeway_seconds,
                    options=decode_options,
                )
            elif alg in _LEGACY_SYMMETRIC_ALGORITHMS and self.jwt_secret:
                claims = jwt.decode(
                    token,
                    self.jwt_secret,
                    algorithms=list(_LEGACY_SYMMETRIC_ALGORITHMS),
                    issuer=self.issuer,
                    audience=self.audience,
                    leeway=self.leeway_seconds,
                    options=decode_options,
                )
            else:
                raise AuthenticationError(
                    "Unsupported token signing algorithm.",
                    code="invalid_token",
                )
        except ExpiredSignatureError as exc:
            raise AuthenticationError(
                "Authentication token has expired. Please refresh your session.",
                code="token_expired",
            ) from exc
        except PyJWKClientError as exc:
            logger.warning("Failed to resolve Supabase JWKS signing key: %s", type(exc).__name__)
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc
        except InvalidTokenError as exc:
            raise AuthenticationError(
                "Invalid authentication token.",
                code="invalid_token",
            ) from exc

        return dict(claims)

    def verify(self, token: str) -> AuthenticatedIdentity:
        """Verify a Supabase JWT and return a typed AuthenticatedIdentity."""
        claims = self._decode_claims(token)

        raw_sub = claims.get("sub")
        if not isinstance(raw_sub, str):
            raise AuthenticationError("Invalid token subject.", code="invalid_token")
        try:
            user_id = uuid.UUID(raw_sub)
        except ValueError as exc:
            raise AuthenticationError("Invalid token subject.", code="invalid_token") from exc

        raw_email = claims.get("email")
        email = (
            raw_email.strip().lower()
            if isinstance(raw_email, str) and raw_email.strip()
            else None
        )
        is_anonymous = bool(claims.get("is_anonymous", False))
        role = str(claims.get("role") or "authenticated")
        raw_session_id = claims.get("session_id")
        session_id = str(raw_session_id).strip() if raw_session_id else None

        return AuthenticatedIdentity(
            user_id=user_id,
            email=email,
            is_anonymous=is_anonymous,
            role=role,
            session_id=session_id,
            claims=claims,
        )
