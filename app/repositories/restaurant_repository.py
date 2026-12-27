"""Restaurant repository — pure SQLAlchemy 2.0 persistence and queries."""

from __future__ import annotations

from collections.abc import Sequence
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert
from sqlalchemy.orm import Session

from app.models.restaurant import Restaurant
from app.services.eta_service import haversine_km


class RestaurantRepository:
    """Data-access layer for `restaurants`."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def get_by_id(self, restaurant_id: str) -> Restaurant | None:
        return self.session.get(Restaurant, restaurant_id)

    def count(self) -> int:
        stmt = select(func.count()).select_from(Restaurant)
        return int(self.session.execute(stmt).scalar_one())

    def get_city_centroid(self, city: str) -> tuple[float, float] | None:
        """Compute reference (lat, lng) from real restaurants registered in the given city."""
        cleaned = city.strip().lower()
        if not cleaned:
            return None
        stmt = select(func.avg(Restaurant.lat), func.avg(Restaurant.lng)).where(
            func.lower(Restaurant.city) == cleaned
        )
        row = self.session.execute(stmt).first()
        if row is None or row[0] is None or row[1] is None:
            return None
        return float(row[0]), float(row[1])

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
        rows_with_dist, total, _, _ = self.list_restaurants_nearby(
            city=city,
            cuisine=cuisine,
            is_open=is_open,
            price_band=price_band,
            min_rating=min_rating,
            query=query,
            limit=limit,
            offset=offset,
        )
        return [r for r, _ in rows_with_dist], total

    def list_restaurants_nearby(
        self,
        *,
        city: str | None = None,
        cuisine: str | None = None,
        is_open: bool | None = None,
        price_band: int | None = None,
        min_rating: float | None = None,
        query: str | None = None,
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> tuple[list[tuple[Restaurant, float | None]], int, float | None, float | None]:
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

        use_geo = (lat is not None and lng is not None) or (radius_km is not None)
        ref_lat = lat
        ref_lng = lng
        if use_geo and (ref_lat is None or ref_lng is None) and city:
            centroid = self.get_city_centroid(city)
            if centroid is not None:
                ref_lat, ref_lng = centroid

        if use_geo and ref_lat is not None and ref_lng is not None:
            data_stmt = select(Restaurant)
            if filters:
                data_stmt = data_stmt.where(*filters)
            candidates = self.session.execute(data_stmt).scalars().all()
            effective_radius = radius_km if radius_km is not None else 10.0
            within: list[tuple[Restaurant, float]] = []
            for rest in candidates:
                dist = haversine_km(ref_lat, ref_lng, rest.lat, rest.lng)
                if dist <= effective_radius:
                    within.append((rest, round(dist, 2)))
            within.sort(key=lambda pair: (pair[1], -pair[0].rating, pair[0].id))
            total = len(within)
            page: list[tuple[Restaurant, float | None]] = [
                (r, d) for r, d in within[offset : offset + limit]
            ]
            return page, total, round(ref_lat, 6), round(ref_lng, 6)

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
        return [(r, None) for r in rows], total, None, None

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
