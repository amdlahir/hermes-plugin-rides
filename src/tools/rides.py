"""Manual ride logging tools: log_ride and list_rides.

Each tool exports a JSON-schema descriptor (consumed by ``ctx.register_tool``)
and an async handler that operates on an open ``aiosqlite`` connection.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import aiosqlite

from src import db
from src.types import Category, Currency, Provider, Ride, RideSource

LOG_RIDE_TOOL: dict[str, Any] = {
    "name": "log_ride",
    "description": (
        "Log a ride taken via Grab, Gojek, or Zig. Amount is in major currency "
        "units (e.g. dollars, not cents). Date must be ISO format (YYYY-MM-DD)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "provider": {"type": "string", "enum": [p.value for p in Provider]},
            "amount": {
                "type": "number",
                "description": "Ride amount in major currency units (e.g. 15.50 = $15.50).",
            },
            "currency": {
                "type": "string",
                "enum": [c.value for c in Currency],
                "default": Currency.SGD.value,
            },
            "date": {"type": "string", "description": "ISO date (YYYY-MM-DD)."},
            "pickup": {"type": "string"},
            "dropoff": {"type": "string"},
            "category": {
                "type": "string",
                "enum": [c.value for c in Category],
                "default": Category.PERSONAL.value,
            },
        },
        "required": ["provider", "amount", "date"],
    },
}

LIST_RIDES_TOOL: dict[str, Any] = {
    "name": "list_rides",
    "description": "List recent rides ordered by date (most recent first).",
    "parameters": {
        "type": "object",
        "properties": {
            "limit": {"type": "integer", "minimum": 1, "maximum": 100, "default": 10},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
        },
    },
}


def _to_cents(amount: float | int) -> int:
    """Convert a major-unit amount (e.g. 15.50) to integer cents (1550)."""
    return int(round(float(amount) * 100))


def _ride_to_display(ride: Ride) -> dict[str, Any]:
    return {
        "id": ride.id,
        "provider": ride.provider.value,
        "amount": ride.original_amount_cents / 100,
        "currency": ride.original_currency.value,
        "date": ride.date.isoformat(),
        "pickup": ride.pickup,
        "dropoff": ride.dropoff,
        "category": ride.category.value,
        "source": ride.source.value,
    }


async def log_ride_handler(
    conn: aiosqlite.Connection, params: dict[str, Any]
) -> dict[str, Any]:
    currency = Currency(params.get("currency", Currency.SGD.value))
    cents = _to_cents(params["amount"])
    ride = Ride(
        provider=Provider(params["provider"]),
        original_amount_cents=cents,
        original_currency=currency,
        # Phase 1: no FX conversion yet — normalized mirrors original.
        normalized_amount_cents=cents,
        normalized_currency=currency,
        date=date.fromisoformat(params["date"]),
        pickup=params.get("pickup"),
        dropoff=params.get("dropoff"),
        category=Category(params.get("category", Category.PERSONAL.value)),
        source=RideSource.MANUAL,
    )
    ride.id = await db.add_ride(conn, ride)
    return {"status": "logged", "ride": _ride_to_display(ride)}


async def list_rides_handler(
    conn: aiosqlite.Connection, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    params = params or {}
    rides = await db.list_rides(
        conn, limit=int(params.get("limit", 10)), offset=int(params.get("offset", 0))
    )
    return {"rides": [_ride_to_display(r) for r in rides]}
