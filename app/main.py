"""FastAPI application factory for Twiggy Genie backend."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app import __version__
from app.api import api_router, health
from app.api.error_handlers import register_exception_handlers
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.db.session import reset_db_state

logger = logging.getLogger(__name__)


def _validate_cors_origins(settings: Settings) -> list[str]:
    origins = settings.cors_origins_list
    if settings.app_env == "production" and any("*" in origin for origin in origins):
        raise ValueError(
            "Wildcard origins are not allowed in CORS_ALLOWED_ORIGINS when APP_ENV='production'."
        )
    return origins


@asynccontextmanager
async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
    """Configure logging on startup and cleanly dispose SQLAlchemy engine on shutdown."""
    settings = get_settings()
    configure_logging(settings.log_level)
    logger.info("Starting %s v%s (env=%s)", settings.app_name, __version__, settings.app_env)
    try:
        yield
    finally:
        reset_db_state()
        logger.info("Shut down %s cleanly.", settings.app_name)


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    origins = _validate_cors_origins(cfg)
    allow_credentials = not any("*" in origin for origin in origins)
    expose_docs = cfg.should_expose_api_docs

    app = FastAPI(
        title=cfg.app_name,
        version=__version__,
        description=(
            "Backend REST API for Twiggy Genie (India AI Open Challenge). "
            "Exposes deterministic restaurant, dish, dietary/allergen safety, cart, "
            "provisional ETA, order preview/confirmation, and structured chat endpoints "
            "for the existing Floot frontend."
        ),
        docs_url="/docs" if expose_docs else None,
        redoc_url="/redoc" if expose_docs else None,
        openapi_url="/openapi.json" if expose_docs else None,
        lifespan=lifespan,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=origins,
        allow_credentials=allow_credentials,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=[
            "Authorization",
            "Content-Type",
            "X-Session-Id",
            "X-User-Id",
            "Idempotency-Key",
        ],
        expose_headers=["Retry-After"],
    )

    register_exception_handlers(app)
    app.include_router(health.router)
    app.include_router(api_router, prefix=cfg.api_prefix)
    return app


app = create_app()
