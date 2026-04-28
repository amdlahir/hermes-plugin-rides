"""Core data types for the rides plugin: enums + Ride dataclass."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, datetime
from enum import Enum


class Provider(str, Enum):
    GRAB = "grab"
    GOJEK = "gojek"
    ZIG = "zig"


class Category(str, Enum):
    WORK = "work"
    PERSONAL = "personal"


class Currency(str, Enum):
    SGD = "SGD"
    USD = "USD"
    MYR = "MYR"


class RideSource(str, Enum):
    MANUAL = "manual"
    EMAIL = "email"
    SCREENSHOT = "screenshot"


@dataclass
class Ride:
    provider: Provider
    original_amount_cents: int
    original_currency: Currency
    normalized_amount_cents: int
    normalized_currency: Currency
    date: date
    pickup: str | None = None
    dropoff: str | None = None
    category: Category = Category.PERSONAL
    source: RideSource = RideSource.MANUAL
    raw_email_id: str | None = None
    confidence: float | None = None
    manually_edited: bool = False
    id: int | None = None
    created_at: datetime | None = None


@dataclass
class Budget:
    currency: Currency
    monthly_limit_cents: int
    alert_threshold: float
    updated_at: datetime | None = None
