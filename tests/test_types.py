"""Tests for the core enums and Ride dataclass."""

from __future__ import annotations

from datetime import date

from src.types import Category, Currency, Provider, Ride, RideSource


def test_provider_values() -> None:
    assert {p.value for p in Provider} == {"grab", "gojek", "zig"}


def test_category_values() -> None:
    assert {c.value for c in Category} == {"work", "personal"}


def test_currency_values() -> None:
    assert {c.value for c in Currency} == {"SGD", "USD", "MYR"}


def test_ride_source_values() -> None:
    assert {s.value for s in RideSource} == {"manual", "email", "screenshot"}


def test_ride_defaults() -> None:
    ride = Ride(
        provider=Provider.GRAB,
        original_amount_cents=1550,
        original_currency=Currency.SGD,
        normalized_amount_cents=1550,
        normalized_currency=Currency.SGD,
        date=date(2026, 4, 27),
    )
    assert ride.category is Category.PERSONAL
    assert ride.source is RideSource.MANUAL
    assert ride.manually_edited is False
    assert ride.id is None
    assert ride.pickup is None
    assert ride.dropoff is None
