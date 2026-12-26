"""Dish ORM model preserving canonical dataset IDs (D0001–D3000)."""

from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base, TimestampMixin
from app.db.types import JSONType

if TYPE_CHECKING:
    from app.models.restaurant import Restaurant


class Dish(TimestampMixin, Base):
    """Menu dish belonging to a restaurant.

    Dataset audit note: 430 dishes in v1 have `spice_level == 0`, so the CHECK
    constraint intentionally allows `0..5` (not `1..5`).
    """

    __tablename__ = "dishes"

    id: Mapped[str] = mapped_column(String(10), primary_key=True)
    restaurant_id: Mapped[str] = mapped_column(
        String(10),
        ForeignKey("restaurants.id", ondelete="CASCADE"),
        nullable=False,
    )
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    veg_type: Mapped[str] = mapped_column(String(16), nullable=False)
    jain_friendly: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    spice_level: Mapped[int] = mapped_column(Integer, nullable=False)
    allergens: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    price: Mapped[int] = mapped_column(Integer, nullable=False)
    prep_minutes: Mapped[int] = mapped_column(Integer, nullable=False)
    rating: Mapped[float] = mapped_column(Float, nullable=False)
    is_available: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)

    restaurant: Mapped[Restaurant] = relationship(back_populates="dishes")

    __table_args__ = (
        CheckConstraint("veg_type IN ('veg', 'egg', 'nonveg')", name="veg_type_valid"),
        CheckConstraint("spice_level >= 0 AND spice_level <= 5", name="spice_level_range"),
        CheckConstraint("price > 0", name="price_positive"),
        CheckConstraint("prep_minutes > 0", name="prep_minutes_positive"),
        CheckConstraint("rating >= 0 AND rating <= 5", name="rating_range"),
        Index("ix_dishes_restaurant_id", "restaurant_id"),
        Index("ix_dishes_veg_type_jain_friendly", "veg_type", "jain_friendly"),
        Index("ix_dishes_spice_level", "spice_level"),
        Index("ix_dishes_price", "price"),
        Index("ix_dishes_name", "name"),
    )

    def __repr__(self) -> str:
        return f"<Dish id={self.id!r} restaurant_id={self.restaurant_id!r} name={self.name!r}>"
