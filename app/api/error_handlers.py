"""Centralized FastAPI exception handlers returning consistent APIErrorResponse JSON."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.exceptions import TwiggyGenieError
from app.core.logging import redact_secrets
from app.schemas.common import APIErrorResponse

logger = logging.getLogger(__name__)


def _error_response(
    *,
    status_code: int,
    error: str,
    code: str,
    details: dict[str, Any] | None = None,
    headers: dict[str, str] | None = None,
) -> JSONResponse:
    payload = APIErrorResponse(
        error=redact_secrets(error),
        code=code,
        details=details or {},
    )
    return JSONResponse(status_code=status_code, content=payload.model_dump(), headers=headers)


def register_exception_handlers(app: FastAPI) -> None:
    """Register centralized exception handlers that never leak internal tracebacks."""

    @app.exception_handler(TwiggyGenieError)
    async def handle_domain_error(_request: Request, exc: TwiggyGenieError) -> JSONResponse:
        return _error_response(
            status_code=exc.status_code,
            error=exc.message,
            code=exc.code,
            details=exc.details,
            headers=exc.headers or None,
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        safe_errors = [
            {
                "loc": [str(part) for part in err.get("loc", ())],
                "msg": str(err.get("msg", "Invalid value")),
                "type": str(err.get("type", "validation_error")),
            }
            for err in exc.errors()
        ]
        return _error_response(
            status_code=422,
            error="Request validation failed.",
            code="request_validation_error",
            details={"fields": safe_errors},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_error(
        _request: Request,
        exc: StarletteHTTPException,
    ) -> JSONResponse:
        detail = exc.detail if isinstance(exc.detail, str) else "HTTP error."
        return _error_response(
            status_code=exc.status_code,
            error=detail,
            code=f"http_{exc.status_code}",
        )

    @app.exception_handler(Exception)
    async def handle_unexpected_error(request: Request, exc: Exception) -> JSONResponse:
        logger.error(
            "Unhandled exception on %s %s: %s",
            request.method,
            request.url.path,
            redact_secrets(str(exc)),
            exc_info=True,
        )
        return _error_response(
            status_code=500,
            error="An internal server error occurred.",
            code="internal_server_error",
        )
