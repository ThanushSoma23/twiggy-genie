"""Delivery ETA estimation service with pluggable TravelTimeProvider interface.

All Haversine-based travel estimates are strictly labelled provisional and must
never be presented as live routing data or guaranteed delivery times.
"""

from __future__ import annotations

import math
from abc import ABC, abstractmethod
from collections.abc import Sequence
from dataclasses import dataclass

from app.core.exceptions import ValidationError
from app.models.restaurant import Restaurant

PROVISIONAL_ETA_DISCLAIMER = (
    "Estimated using provisional straight-line (Haversine) distance and an assumed average speed. "
    "This does not reflect live traffic conditions and is NOT a guaranteed delivery time."
)


@dataclass(frozen=True)
class TravelTimeEstimate:
    """Output returned by any TravelTimeProvider implementation."""

    distance_km: float
    travel_minutes: int
    is_provisional: bool
    provider_name: str
    estimate_label: str


@dataclass(frozen=True)
class ETAResult:
    """Combined preparation + travel time ETA estimate."""

    prep_minutes: int
    travel_minutes: int
    total_eta_minutes: int
    distance_km: float
    is_provisional: bool
    provider_name: str
    estimate_label: str
    disclaimer: str


class TravelTimeProvider(ABC):
    """Interface allowing real routing APIs to replace provisional Haversine estimates."""

    @abstractmethod
    def estimate_travel_minutes(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        *,
        city: str | None = None,
    ) -> TravelTimeEstimate:
        """Estimate travel distance and minutes between two WGS-84 coordinates."""


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    """Compute great-circle distance in kilometers between two lat/lng points."""
    radius_km = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lng2 - lng1)

    a = (
        math.sin(delta_phi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(max(0.0, 1.0 - a)))
    return radius_km * c


def _validate_coordinates(lat: float, lng: float, label: str) -> None:
    if not (-90.0 <= lat <= 90.0):
        raise ValidationError(f"Invalid {label} latitude: {lat}.")
    if not (-180.0 <= lng <= 180.0):
        raise ValidationError(f"Invalid {label} longitude: {lng}.")


class ProvisionalHaversineProvider(TravelTimeProvider):
    """Default provisional travel estimator using straight-line Haversine distance.

    Uses a simple configurable average speed (km/h) plus a fixed dispatch buffer.
    Always marks results as `is_provisional=True`.
    """

    def __init__(
        self,
        *,
        assumed_avg_speed_kmh: float = 22.0,
        dispatch_buffer_minutes: int = 5,
    ) -> None:
        if assumed_avg_speed_kmh <= 0:
            raise ValidationError("assumed_avg_speed_kmh must be positive.")
        if dispatch_buffer_minutes < 0:
            raise ValidationError("dispatch_buffer_minutes cannot be negative.")
        self.assumed_avg_speed_kmh = assumed_avg_speed_kmh
        self.dispatch_buffer_minutes = dispatch_buffer_minutes

    def estimate_travel_minutes(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        *,
        city: str | None = None,
    ) -> TravelTimeEstimate:
        _ = city  # Provisional heuristic does not invent city-specific live traffic.
        _validate_coordinates(origin_lat, origin_lng, "origin")
        _validate_coordinates(dest_lat, dest_lng, "destination")

        distance = haversine_km(origin_lat, origin_lng, dest_lat, dest_lng)
        travel_raw = (distance / self.assumed_avg_speed_kmh) * 60.0
        travel_minutes = self.dispatch_buffer_minutes + math.ceil(travel_raw)
        return TravelTimeEstimate(
            distance_km=round(distance, 2),
            travel_minutes=max(self.dispatch_buffer_minutes, travel_minutes),
            is_provisional=True,
            provider_name="provisional_haversine",
            estimate_label="provisional estimate (not guaranteed)",
        )


class ETAService:
    """Calculates delivery ETA = max(prep_minutes) + travel_minutes."""

    def __init__(self, provider: TravelTimeProvider | None = None) -> None:
        self.provider = provider or ProvisionalHaversineProvider()

    def calculate_delivery_eta(
        self,
        restaurant: Restaurant,
        prep_minutes_list: Sequence[int],
        dest_lat: float,
        dest_lng: float,
    ) -> ETAResult:
        """Calculate ETA from restaurant coordinates and cart/dish prep times."""
        if not prep_minutes_list:
            raise ValidationError("At least one prep_minutes value is required to calculate ETA.")
        if any(minutes < 0 for minutes in prep_minutes_list):
            raise ValidationError("prep_minutes values cannot be negative.")

        prep_minutes = max(prep_minutes_list)
        travel = self.provider.estimate_travel_minutes(
            restaurant.lat,
            restaurant.lng,
            dest_lat,
            dest_lng,
            city=restaurant.city,
        )
        disclaimer = (
            PROVISIONAL_ETA_DISCLAIMER
            if travel.is_provisional
            else "Travel time supplied by configured routing provider; not a guaranteed arrival."
        )
        return ETAResult(
            prep_minutes=prep_minutes,
            travel_minutes=travel.travel_minutes,
            total_eta_minutes=prep_minutes + travel.travel_minutes,
            distance_km=travel.distance_km,
            is_provisional=travel.is_provisional,
            provider_name=travel.provider_name,
            estimate_label=travel.estimate_label,
            disclaimer=disclaimer,
        )

    def prep_only_provisional_eta(self, prep_minutes_list: Sequence[int]) -> ETAResult:
        """Return a clearly marked provisional prep-only ETA when user coords are absent."""
        if not prep_minutes_list:
            raise ValidationError("At least one prep_minutes value is required to calculate ETA.")
        if any(minutes < 0 for minutes in prep_minutes_list):
            raise ValidationError("prep_minutes values cannot be negative.")
        prep_minutes = max(prep_minutes_list)
        return ETAResult(
            prep_minutes=prep_minutes,
            travel_minutes=0,
            total_eta_minutes=prep_minutes,
            distance_km=0.0,
            is_provisional=True,
            provider_name="prep_only_provisional",
            estimate_label="provisional prep-time only (travel time excluded; coordinates missing)",
            disclaimer=(
                "User delivery coordinates were not supplied; this provisional figure reflects "
                "kitchen preparation time only and excludes travel time."
            ),
        )
