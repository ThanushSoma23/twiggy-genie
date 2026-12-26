"""Domain exception hierarchy for Twiggy Genie backend."""

from __future__ import annotations

from typing import Any


class TwiggyGenieError(Exception):
    """Base exception for all application errors."""

    def __init__(
        self,
        message: str,
        *,
        code: str = "twiggy_error",
        status_code: int = 500,
        details: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.code = code
        self.status_code = status_code
        self.details = details or {}
        self.headers = headers or {}


class DatabaseConfigurationError(TwiggyGenieError):
    """Raised when DATABASE_URL or database settings are missing or invalid."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="database_configuration_error", status_code=500)


class NotFoundError(TwiggyGenieError):
    """Raised when a requested entity does not exist."""

    def __init__(self, message: str, *, code: str = "not_found") -> None:
        super().__init__(message, code=code, status_code=404)


class ValidationError(TwiggyGenieError):
    """Raised when domain validation fails."""

    def __init__(self, message: str, *, code: str = "validation_error") -> None:
        super().__init__(message, code=code, status_code=400)


class ConflictError(TwiggyGenieError):
    """Raised when an action conflicts with current state (e.g., mixed restaurant cart)."""

    def __init__(self, message: str, *, code: str = "conflict") -> None:
        super().__init__(message, code=code, status_code=409)


class DatasetValidationError(TwiggyGenieError):
    """Raised when dataset files fail integrity validation prior to import."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="dataset_validation_error", status_code=400)


class SafetyViolationError(TwiggyGenieError):
    """Raised when a dish or cart violates dietary or allergen constraints."""

    def __init__(self, message: str, *, code: str = "safety_violation") -> None:
        super().__init__(message, code=code, status_code=422)


class RestaurantClosedError(TwiggyGenieError):
    """Raised when an operation attempts to order from a closed restaurant."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="restaurant_closed", status_code=409)


class BudgetExceededError(TwiggyGenieError):
    """Raised when a cart or order exceeds the user's budget limit."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="budget_exceeded", status_code=422)


class ConfirmationRequiredError(TwiggyGenieError):
    """Raised when order confirmation is missing, invalid, or expired."""

    def __init__(self, message: str, *, code: str = "confirmation_required") -> None:
        super().__init__(message, code=code, status_code=409)


class HighValueConfirmationRequiredError(ConfirmationRequiredError):
    """Raised when an order above the threshold lacks extra explicit confirmation."""

    def __init__(self, message: str) -> None:
        super().__init__(message, code="high_value_confirmation_required")


class AuthenticationError(TwiggyGenieError):
    """Raised when authentication is missing, malformed, invalid, or expired."""

    def __init__(self, message: str, *, code: str = "authentication_required") -> None:
        super().__init__(message, code=code, status_code=401)


class ForbiddenError(TwiggyGenieError):
    """Raised when an authenticated request attempts a forbidden identity action."""

    def __init__(self, message: str, *, code: str = "forbidden") -> None:
        super().__init__(message, code=code, status_code=403)


class RateLimitExceededError(TwiggyGenieError):
    """Raised when a caller exceeds the configured request rate limit."""

    def __init__(
        self,
        message: str,
        *,
        retry_after_seconds: int,
        limit: int,
        window_seconds: int,
        code: str = "rate_limit_exceeded",
    ) -> None:
        retry_after = max(1, int(retry_after_seconds))
        super().__init__(
            message,
            code=code,
            status_code=429,
            details={
                "retry_after_seconds": retry_after,
                "limit": limit,
                "window_seconds": window_seconds,
            },
            headers={"Retry-After": str(retry_after)},
        )
