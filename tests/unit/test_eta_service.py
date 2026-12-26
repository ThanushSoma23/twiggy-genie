"""Unit tests for provisional ETA estimation and pluggable TravelTimeProvider."""

from __future__ import annotations

import pytest

from app.core.exceptions import ValidationError
from app.models.restaurant import Restaurant
from app.services.eta_service import (
    PROVISIONAL_ETA_DISCLAIMER,
    ETAService,
    ProvisionalHaversineProvider,
    TravelTimeEstimate,
    TravelTimeProvider,
)

pytestmark = pytest.mark.unit


def _restaurant() -> Restaurant:
    return Restaurant(
        id="R001",
        name="Chaat Hub 1",
        city="Bengaluru",
        cuisine="South Indian",
        description="South Indian favourites in Bengaluru, cooked fresh.",
        lat=13.04221,
        lng=77.61355,
        rating=4.7,
        open_hours="10:00-23:00",
        is_open=True,
        price_band=2,
    )


class _StubRoutingProvider(TravelTimeProvider):
    def estimate_travel_minutes(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
        *,
        city: str | None = None,
    ) -> TravelTimeEstimate:
        return TravelTimeEstimate(
            distance_km=3.4,
            travel_minutes=14,
            is_provisional=False,
            provider_name="stub_routing",
            estimate_label="routing provider estimate",
        )


def test_haversine_eta_is_explicitly_provisional_and_not_guaranteed() -> None:
    eta_service = ETAService(ProvisionalHaversineProvider())
    result = eta_service.calculate_delivery_eta(_restaurant(), [10, 22, 15], 12.9716, 77.5946)

    assert result.prep_minutes == 22
    assert result.travel_minutes > 0
    assert result.total_eta_minutes == result.prep_minutes + result.travel_minutes
    assert result.distance_km > 0
    assert result.is_provisional is True
    assert result.provider_name == "provisional_haversine"
    assert "provisional" in result.estimate_label.lower()
    assert "not guaranteed" in result.estimate_label.lower()
    assert result.disclaimer == PROVISIONAL_ETA_DISCLAIMER


def test_pluggable_travel_time_provider_swaps_cleanly() -> None:
    eta_service = ETAService(provider=_StubRoutingProvider())
    result = eta_service.calculate_delivery_eta(_restaurant(), [12, 18], 12.9716, 77.5946)

    assert result.prep_minutes == 18
    assert result.travel_minutes == 14
    assert result.total_eta_minutes == 32
    assert result.is_provisional is False
    assert result.provider_name == "stub_routing"


def test_prep_only_provisional_eta_and_validation() -> None:
    eta_service = ETAService()
    prep_only = eta_service.prep_only_provisional_eta([10, 15])
    assert prep_only.is_provisional is True
    assert prep_only.prep_minutes == 15
    assert prep_only.travel_minutes == 0
    assert prep_only.total_eta_minutes == 15
    assert "provisional" in prep_only.estimate_label.lower()

    with pytest.raises(ValidationError):
        eta_service.calculate_delivery_eta(_restaurant(), [], 12.97, 77.59)
    with pytest.raises(ValidationError):
        eta_service.calculate_delivery_eta(_restaurant(), [10], 95.0, 77.59)
