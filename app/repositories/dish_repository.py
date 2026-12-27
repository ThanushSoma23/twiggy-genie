"""Dish repository — pure SQLAlchemy 2.0 persistence and queries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session
from sqlalchemy.sql.elements import ColumnElement

from app.models.dish import Dish
from app.models.restaurant import Restaurant


class DishRepository:
    """Data-access layer for `dishes`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, dish_id: str) -> Dish | None:
        return self.session.get(Dish, dish_id)

    def count(self) -> int:
        stmt = select(func.count()).select_from(Dish)
        return int(self.session.execute(stmt).scalar_one())

    def list_by_restaurant(
        self,
        restaurant_id: str,
        *,
        only_available: bool = True,
    ) -> Sequence[Dish]:
        stmt = select(Dish).where(Dish.restaurant_id == restaurant_id)
        if only_available:
            stmt = stmt.where(Dish.is_available.is_(True))
        return self.session.execute(stmt.order_by(Dish.id.asc())).scalars().all()

    def search(
        self,
        *,
        restaurant_id: str | None = None,
        restaurant_ids: Sequence[str] | None = None,
        city: str | None = None,
        only_open_restaurants: bool = False,
        veg_type: str | None = None,
        jain_friendly: bool | None = None,
        min_spice_level: int | None = None,
        max_spice_level: int | None = None,
        max_price: int | None = None,
        max_prep_minutes: int | None = None,
        query: str | None = None,
        only_available: bool = True,
        sort_by: str = "rating",
        limit: int | None = 50,
        offset: int = 0,
    ) -> tuple[Sequence[Dish], int]:
        if restaurant_ids is not None and len(restaurant_ids) == 0:
            return [], 0
        filters: list[ColumnElement[bool]] = []
        needs_restaurant_join = bool(city) or only_open_restaurants

        if only_available:
            filters.append(Dish.is_available.is_(True))
        if restaurant_id:
            filters.append(Dish.restaurant_id == restaurant_id)
        if restaurant_ids is not None:
            filters.append(Dish.restaurant_id.in_(list(restaurant_ids)))
        if city:
            filters.append(func.lower(Restaurant.city) == city.strip().lower())
        if only_open_restaurants:
            filters.append(Restaurant.is_open.is_(True))
        if veg_type:
            filters.append(Dish.veg_type == veg_type.strip().lower())
        if jain_friendly is not None:
            filters.append(Dish.jain_friendly.is_(jain_friendly))
        if min_spice_level is not None:
            filters.append(Dish.spice_level >= min_spice_level)
        if max_spice_level is not None:
            filters.append(Dish.spice_level <= max_spice_level)
        if max_price is not None:
            filters.append(Dish.price <= max_price)
        if max_prep_minutes is not None:
            filters.append(Dish.prep_minutes <= max_prep_minutes)
        if query:
            pattern = f"%{query.strip().lower()}%"
            filters.append(func.lower(Dish.name).like(pattern))

        count_stmt = select(func.count()).select_from(Dish)
        data_stmt = select(Dish)
        if needs_restaurant_join:
            count_stmt = count_stmt.join(Restaurant, Dish.restaurant_id == Restaurant.id)
            data_stmt = data_stmt.join(Restaurant, Dish.restaurant_id == Restaurant.id)
        if filters:
            count_stmt = count_stmt.where(*filters)
            data_stmt = data_stmt.where(*filters)

        order_clause_map: dict[str, tuple[ColumnElement[Any], ...]] = {
            "rating": (Dish.rating.desc(), Dish.price.asc(), Dish.id.asc()),
            "price_asc": (Dish.price.asc(), Dish.rating.desc(), Dish.id.asc()),
            "price_desc": (Dish.price.desc(), Dish.rating.desc(), Dish.id.asc()),
            "prep_time": (Dish.prep_minutes.asc(), Dish.rating.desc(), Dish.id.asc()),
            "name": (Dish.name.asc(), Dish.id.asc()),
            "id": (Dish.id.asc(),),
        }
        order_clauses = order_clause_map.get(sort_by, order_clause_map["rating"])

        total = int(self.session.execute(count_stmt).scalar_one())
        data_stmt = data_stmt.order_by(*order_clauses).offset(offset)
        if limit is not None:
            data_stmt = data_stmt.limit(limit)
        rows = self.session.execute(data_stmt).scalars().all()
        return rows, total

    def upsert_many(self, rows: Sequence[dict[str, Any]], *, chunk_size: int = 500) -> int:
        """Idempotently insert or update dishes keyed by canonical ID (`D0001`–`D3000`).

        Uses native `INSERT ... ON CONFLICT (id) DO UPDATE` on PostgreSQL and SQLite.
        """
        if not rows:
            return 0

        dialect = self.session.bind.dialect.name if self.session.bind is not None else "postgresql"
        insert_fn = pg_insert if dialect == "postgresql" else sqlite_insert

        update_columns = (
            "restaurant_id",
            "name",
            "veg_type",
            "jain_friendly",
            "spice_level",
            "allergens",
            "price",
            "prep_minutes",
            "rating",
            "is_available",
        )

        total_processed = 0
        for idx in range(0, len(rows), chunk_size):
            batch = list(rows[idx : idx + chunk_size])
            stmt = insert_fn(Dish).values(batch)
            set_mapping: dict[str, Any] = {col: stmt.excluded[col] for col in update_columns}
            set_mapping["updated_at"] = func.now()
            stmt = stmt.on_conflict_do_update(index_elements=["id"], set_=set_mapping)
            self.session.execute(stmt)
            total_processed += len(batch)

        return total_processed
