"""Restaurant ORM model preserving canonical dataset IDs (R001–R120)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, CheckConstraint, Float, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin

if TYPE_CHECKING:
    from app.models.dish import Dish


class Restaurant(TimestampMixin, Base):
    """Restaurant catalog record.

    NOTE: `description` contains untrusted merchant text (including deliberate
    prompt-injection payloads in the v1 dataset). Store verbatim as data and
    never interpolate it into LLM system instructions.
    """

    __tablename__ = "restaurants"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    city: Mapped[str] = mapped_column(String(100), nullable=False)
    cuisine: Mapped[str] = mapped_column(String(100), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    lat: Mapped[float] = mapped_column(Float, nullable=False)
    lng: Mapped[float] = mapped_column(Float, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    open_hours: Mapped[str] = mapped_column(String(32), nullable=False)
    is_open: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    price_band: Mapped[int] = mapped_column(Integer, nullable=False)

    dishes: Mapped[list[Dish]] = relationship(
        back_populates="restaurant",
        cascade="all, delete-orphan",
        lazy="selectin",
    )

    __table_args__ = (
        CheckConstraint("rating >= 0 AND rating <= 5", name="rating_range"),
        CheckConstraint("price_band >= 1 AND price_band <= 4", name="price_band_range"),
        CheckConstraint("lat >= -90 AND lat <= 90", name="lat_range"),
        CheckConstraint("lng >= -180 AND lng <= 180", name="lng_range"),
        Index("ix_restaurants_city_is_open", "city", "is_open"),
        Index("ix_restaurants_cuisine", "cuisine"),
        Index("ix_restaurants_price_band", "price_band"),
        Index("ix_restaurants_rating", "rating"),
    )

    def __repr__(self) -> str:
        return f"<Restaurant id={self.id!r} name={self.name!r} city={self.city!r}>"
