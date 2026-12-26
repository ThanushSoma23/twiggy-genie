"""Restaurant repository — pure SQLAlchemy 2.0 persistence and queries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models.restaurant import Restaurant


class RestaurantRepository:
    """Data-access layer for `restaurants`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, restaurant_id: str) -> Restaurant | None:
        return self.session.get(Restaurant, restaurant_id)

    def count(self) -> int:
        stmt = select(func.count()).select_from(Restaurant)
        return int(self.session.execute(stmt).scalar_one())

    def list_restaurants(
        self,
        *,
        city: str | None = None,
        cuisine: str | None = None,
        is_open: bool | None = None,
        price_band: int | None = None,
        min_rating: float | None = None,
        query: str | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[Sequence[Restaurant], int]:
        filters = []
        if city:
            filters.append(func.lower(Restaurant.city) == city.strip().lower())
        if cuisine:
            filters.append(func.lower(Restaurant.cuisine) == cuisine.strip().lower())
        if is_open is not None:
            filters.append(Restaurant.is_open.is_(is_open))
        if price_band is not None:
            filters.append(Restaurant.price_band == price_band)
        if min_rating is not None:
            filters.append(Restaurant.rating >= min_rating)
        if query:
            pattern = f"%{query.strip().lower()}%"
            filters.append(func.lower(Restaurant.name).like(pattern))

        count_stmt = select(func.count()).select_from(Restaurant)
        data_stmt = select(Restaurant)
        if filters:
            count_stmt = count_stmt.where(*filters)
            data_stmt = data_stmt.where(*filters)

        total = int(self.session.execute(count_stmt).scalar_one())
        rows = (
            self.session.execute(
                data_stmt.order_by(Restaurant.rating.desc(), Restaurant.id.asc())
                .limit(limit)
                .offset(offset)
            )
            .scalars()
            .all()
        )
        return rows, total

    def upsert_many(self, rows: Sequence[dict[str, Any]], *, chunk_size: int = 200) -> int:
        """Idempotently insert or update restaurants keyed by canonical ID (`R001`–`R120`).

        Uses native `INSERT ... ON CONFLICT (id) DO UPDATE` on PostgreSQL and SQLite.
        """
        if not rows:
            return 0

        dialect = self.session.bind.dialect.name if self.session.bind is not None else "postgresql"
        insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert

        update_columns = (
            "name",
            "city",
            "cuisine",
            "description",
            "lat",
            "lng",
            "rating",
            "open_hours",
            "is_open",
            "price_band",
        )

        total_processed = 0
        for idx in range(0, len(rows), chunk_size):
            batch = list(rows[idx : idx + chunk_size])
            stmt = insert_fn(Restaurant).values(batch)
            set_mapping: dict[str, Any] = {col: stmt.excluded[col] for col in update_columns}
            set_mapping["updated_at"] = func.now()
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=set_mapping)
            self.session.execute(stmt)
            total_processed += len(batch)

        return total_processed
