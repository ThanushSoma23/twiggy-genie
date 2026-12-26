"""Managed database session and identity context for MCP tool execution."""

from __future__ import annotations

import uuid
from collections.abc import Callable, Generator
from contextlib import contextmanager
from dataclasses import dataclass, field
from decimal import Decimal

from sqlalchemy.orm import Session

from app.db.session import get_session_factory
from app.schemas.common import DietType


@dataclass
class ToolExecutionContext:
    """Scoped user/session identity and safety defaults passed into MCP tool execution.

    Models never receive direct database handles or credentials; every tool
    executes inside a managed SQLAlchemy session created by this context.
    """

    session_key: str = "guest-default"
    user_id: uuid.UUID | None = None
    default_diet_type: DietType | str | None = None
    default_excluded_allergens: list[str] = field(default_factory=list)
    default_budget_limit: Decimal | None = None
    session_factory: Callable[[], Session] | None = None
    _bound_session: Session | None = None

    @contextmanager
    def managed_session(self, *, commit: bool = False) -> Generator[Session, None, None]:
        """Yield a managed DB session, committing writes cleanly and rolling back on error."""
        if self._bound_session is not None:
            try:
                yield self._bound_session
                if commit:
                    self._bound_session.commit()
            except Exception:
                self._bound_session.rollback()
                raise
            return

        factory = self.session_factory or get_session_factory()
        session = factory()
        try:
            yield session
            if commit:
                session.commit()
        except Exception:
            session.rollback()
            raise
        finally:
            session.close()
