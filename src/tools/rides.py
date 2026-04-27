"""Manual ride CRUD tools: log_ride, list_rides, search_rides, update_ride, delete_ride.

Each tool exports a JSON-schema descriptor (consumed by ``ctx.register_tool``)
and an async handler that operates on an open ``aiosqlite`` connection.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import aiosqlite

from src import currency as _currency
from src import db
from src.types import Category, Currency, Provider, Ride, RideSource

# All ride totals normalize to this currency so analytics are comparable across
# providers and trips. Hardcoded for Phase 3; configurable in a later phase.
DEFAULT_CURRENCY = Currency.SGD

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
        "normalized_amount": ride.normalized_amount_cents / 100,
        "normalized_currency": ride.normalized_currency.value,
        "date": ride.date.isoformat(),
        "pickup": ride.pickup,
        "dropoff": ride.dropoff,
        "category": ride.category.value,
        "source": ride.source.value,
    }


async def log_ride_handler(
    conn: aiosqlite.Connection,
    params: dict[str, Any],
    *,
    rate_fetcher: _currency.RateFetcher = _currency.fetch_rate_from_api,
) -> dict[str, Any]:
    original_currency = Currency(params.get("currency", DEFAULT_CURRENCY.value))
    original_cents = _to_cents(params["amount"])
    normalized_cents = await _currency.convert_amount_cents(
        conn,
        original_cents,
        original_currency,
        DEFAULT_CURRENCY,
        fetcher=rate_fetcher,
    )
    ride = Ride(
        provider=Provider(params["provider"]),
        original_amount_cents=original_cents,
        original_currency=original_currency,
        normalized_amount_cents=normalized_cents,
        normalized_currency=DEFAULT_CURRENCY,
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


SEARCH_RIDES_TOOL: dict[str, Any] = {
    "name": "search_rides",
    "description": (
        "Search rides by any combination of provider, category, date range, "
        "and substring match against pickup/dropoff."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "provider": {"type": "string", "enum": [p.value for p in Provider]},
            "category": {"type": "string", "enum": [c.value for c in Category]},
            "start_date": {"type": "string", "description": "ISO date (inclusive)."},
            "end_date": {"type": "string", "description": "ISO date (inclusive)."},
            "pickup_contains": {"type": "string"},
            "dropoff_contains": {"type": "string"},
            "limit": {"type": "integer", "minimum": 1, "maximum": 200, "default": 50},
            "offset": {"type": "integer", "minimum": 0, "default": 0},
        },
    },
}

UPDATE_RIDE_TOOL: dict[str, Any] = {
    "name": "update_ride",
    "description": (
        "Update a ride's mutable details (category, amount, pickup, dropoff). "
        "Identify the ride by id; immutable fields like provider/date cannot be changed."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "id": {"type": "integer"},
            "category": {"type": "string", "enum": [c.value for c in Category]},
            "amount": {
                "type": "number",
                "description": "New amount in major currency units (e.g. 15.50 = $15.50).",
            },
            "pickup": {"type": "string"},
            "dropoff": {"type": "string"},
        },
        "required": ["id"],
    },
}

DELETE_RIDE_TOOL: dict[str, Any] = {
    "name": "delete_ride",
    "description": "Delete a ride by id. Returns whether a row was removed.",
    "parameters": {
        "type": "object",
        "properties": {"id": {"type": "integer"}},
        "required": ["id"],
    },
}


async def search_rides_handler(
    conn: aiosqlite.Connection, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    params = params or {}
    rides = await db.search_rides(
        conn,
        provider=Provider(params["provider"]) if params.get("provider") else None,
        category=Category(params["category"]) if params.get("category") else None,
        start_date=date.fromisoformat(params["start_date"]) if params.get("start_date") else None,
        end_date=date.fromisoformat(params["end_date"]) if params.get("end_date") else None,
        pickup_contains=params.get("pickup_contains"),
        dropoff_contains=params.get("dropoff_contains"),
        limit=int(params.get("limit", 50)),
        offset=int(params.get("offset", 0)),
    )
    return {"rides": [_ride_to_display(r) for r in rides]}


async def update_ride_handler(
    conn: aiosqlite.Connection,
    params: dict[str, Any],
    *,
    rate_fetcher: _currency.RateFetcher = _currency.fetch_rate_from_api,
) -> dict[str, Any]:
    ride_id = int(params["id"])
    fields: dict[str, Any] = {}
    if "category" in params:
        fields["category"] = Category(params["category"]).value
    if "amount" in params:
        existing = await db.get_ride(conn, ride_id)
        if existing is None:
            return {"status": "not_found", "id": ride_id}
        cents = _to_cents(params["amount"])
        fields["original_amount_cents"] = cents
        # Re-FX with the ride's immutable original_currency so a USD ride stays
        # USD on disk but its SGD-normalized total stays accurate.
        fields["normalized_amount_cents"] = await _currency.convert_amount_cents(
            conn, cents, existing.original_currency, DEFAULT_CURRENCY,
            fetcher=rate_fetcher,
        )
    if "pickup" in params:
        fields["pickup"] = params["pickup"]
    if "dropoff" in params:
        fields["dropoff"] = params["dropoff"]

    updated = await db.update_ride(conn, ride_id, fields)
    if updated is None:
        return {"status": "not_found", "id": ride_id}
    return {"status": "updated", "ride": _ride_to_display(updated)}


async def delete_ride_handler(
    conn: aiosqlite.Connection, params: dict[str, Any]
) -> dict[str, Any]:
    ride_id = int(params["id"])
    removed = await db.delete_ride(conn, ride_id)
    return {"status": "deleted" if removed else "not_found", "id": ride_id}
