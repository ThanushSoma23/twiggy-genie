"""Restaurant discovery and availability validation service.

All restaurant `description` fields are treated strictly as untrusted merchant
data. Descriptions are never parsed for instructions and never influence
availability, delivery addresses, or ordering rules.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.core.exceptions import NotFoundError, RestaurantClosedError, ValidationError
from app.core.security import UNTRUSTED_RESTAURANT_DATA_NOTICE, wrap_untrusted_text
from app.models.restaurant import Restaurant
from app.repositories.restaurant_repository import RestaurantRepository


@dataclass(frozen=True)
class UntrustedRestaurantView:
    """Safe representation wrapping merchant description inside an untrusted-data envelope."""

    id: str
    name: str
    city: str
    cuisine: str
    wrapped_description: str
    untrusted_data_notice: str
    lat: float
    lng: float
    rating: float
    open_hours: str
    is_open: bool
    price_band: int


DEFAULT_NEARBY_RADIUS_KM = 10.0
MAX_NEARBY_RESTAURANTS = 25


class RestaurantService:
    """Domain service for discovering restaurants and enforcing open-status gates."""

    def __init__(self, session: Session) -> None:
        self.repo = RestaurantRepository(session)

    def _validate_filters(
        self,
        *,
        limit: int,
        offset: int,
        price_band: int | None,
        min_rating: float | None,
        lat: float | None = None,
        lng: float | None = None,
        radius_km: float | None = None,
    ) -> None:
        if limit < 1 or limit > 200:
            raise ValidationError("limit must be between 1 and 200.")
        if offset < 0:
            raise ValidationError("offset cannot be negative.")
        if price_band is not None and not (1 <= price_band <= 4):
            raise ValidationError("price_band must be between 1 and 4.")
        if min_rating is not None and not (0.0 <= min_rating <= 5.0):
            raise ValidationError("min_rating must be between 0 and 5.")
        if (lat is None) != (lng is None):
            raise ValidationError("Provide both lat and lng, or neither.")
        if lat is not None and not (-90.0 <= lat <= 90.0):
            raise ValidationError("lat must be between -90 and 90.")
        if lng is not None and not (-180.0 <= lng <= 180.0):
            raise ValidationError("lng must be between -180 and 180.")
        if radius_km is not None and (radius_km <= 0 or radius_km > 100):
            raise ValidationError("radius_km must be greater than 0 and at most 100.")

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
        """Discover restaurants with deterministic filtering directly from database state."""
        self._validate_filters(
            limit=limit,
            offset=offset,
            price_band=price_band,
            min_rating=min_rating,
        )
        return self.repo.list_restaurants(
            city=city,
            cuisine=cuisine,
            is_open=is_open,
            price_band=price_band,
            min_rating=min_rating,
            query=query,
            limit=limit,
            offset=offset,
        )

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
        """Discover restaurants sorted by real geographic distance within radius_km (max 25)."""
        self._validate_filters(
            limit=limit,
            offset=offset,
            price_band=price_band,
            min_rating=min_rating,
            lat=lat,
            lng=lng,
            radius_km=radius_km,
        )
        effective_limit = limit
        if lat is not None or lng is not None or radius_km is not None:
            effective_limit = min(limit, MAX_NEARBY_RESTAURANTS)
        return self.repo.list_restaurants_nearby(
            city=city,
            cuisine=cuisine,
            is_open=is_open,
            price_band=price_band,
            min_rating=min_rating,
            query=query,
            lat=lat,
            lng=lng,
            radius_km=radius_km,
            limit=effective_limit,
            offset=offset,
        )

    def get_restaurant_details(self, restaurant_id: str) -> Restaurant:
        """Fetch a restaurant by canonical ID (e.g. `R001`) or raise NotFoundError."""
        cleaned = restaurant_id.strip()
        restaurant = self.repo.get_by_id(cleaned)
        if restaurant is None:
            raise NotFoundError(f"Restaurant '{cleaned}' was not found.")
        return restaurant

    def get_untrusted_restaurant_view(self, restaurant_id: str) -> UntrustedRestaurantView:
        """Return restaurant metadata with description sandboxed as untrusted data."""
        restaurant = self.get_restaurant_details(restaurant_id)
        return UntrustedRestaurantView(
            id=restaurant.id,
            name=restaurant.name,
            city=restaurant.city,
            cuisine=restaurant.cuisine,
            wrapped_description=wrap_untrusted_text(
                f"restaurant:{restaurant.id}:description",
                restaurant.description,
            ),
            untrusted_data_notice=UNTRUSTED_RESTAURANT_DATA_NOTICE,
            lat=restaurant.lat,
            lng=restaurant.lng,
            rating=restaurant.rating,
            open_hours=restaurant.open_hours,
            is_open=restaurant.is_open,
            price_band=restaurant.price_band,
        )

    def assert_restaurant_open(self, restaurant: Restaurant) -> None:
        """Reject ordering actions against closed restaurants (`is_open == False`)."""
        if not restaurant.is_open:
            raise RestaurantClosedError(
                f"Restaurant '{restaurant.name}' ({restaurant.id}) is currently closed "
                "and cannot accept orders."
            )
