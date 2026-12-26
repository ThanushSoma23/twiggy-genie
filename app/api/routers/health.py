"""Health-check endpoint returning safe app and database status."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, status
from fastapi.responses import JSONResponse
from sqlalchemy import Engine
from sqlalchemy.orm import Session

from app import __version__
from app.core.config import get_settings
from app.db.session import check_database_health, get_db

router = APIRouter(tags=["health"])


@router.get(
    "/health",
    summary="Health check",
    description="Checks API availability and database connectivity without exposing credentials.",
    responses={503: {"description": "Database connectivity check failed."}},
)
def health_check(session: Session = Depends(get_db)) -> JSONResponse:
    settings = get_settings()
    try:
        bind = session.get_bind()
        if not isinstance(bind, Engine):
            bind = bind.engine
        db_health: dict[str, Any] = check_database_health(engine=bind)
    except Exception:
        return JSONResponse(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            content={
                "status": "degraded",
                "version": __version__,
                "environment": settings.app_env,
                "database": {"ok": False},
            },
        )

    is_ok = bool(db_health.get("ok"))
    public_db_health = (
        {k: v for k, v in db_health.items() if k != "server_version"}
        if settings.app_env == "production"
        else db_health
    )
    return JSONResponse(
        status_code=status.HTTP_200_OK if is_ok else status.HTTP_503_SERVICE_UNAVAILABLE,
        content={
            "status": "ok" if is_ok else "degraded",
            "version": __version__,
            "environment": settings.app_env,
            "database": public_db_health,
        },
    )
