"""Tests for the log_ride / list_rides tool handlers."""

from __future__ import annotations

import pytest

from src import db
from src.tools import rides as rides_tools


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


def test_log_ride_tool_schema_shape() -> None:
    schema = rides_tools.LOG_RIDE_TOOL
    assert schema["name"] == "log_ride"
    params = schema["parameters"]
    assert params["type"] == "object"
    assert set(params["required"]) == {"provider", "amount", "date"}
    assert set(params["properties"]["provider"]["enum"]) == {"grab", "gojek", "zig"}


def test_list_rides_tool_schema_shape() -> None:
    schema = rides_tools.LIST_RIDES_TOOL
    assert schema["name"] == "list_rides"
    assert schema["parameters"]["properties"]["limit"]["default"] == 10


async def test_log_ride_handler_converts_amount_to_cents_and_returns_dollars(conn) -> None:
    result = await rides_tools.log_ride_handler(
        conn,
        {
            "provider": "grab",
            "amount": 15.5,
            "currency": "SGD",
            "date": "2026-04-27",
            "pickup": "Orchard",
            "dropoff": "Bugis",
            "category": "personal",
        },
    )
    assert result["status"] == "logged"
    assert result["ride"]["amount"] == 15.5
    assert result["ride"]["currency"] == "SGD"
    assert result["ride"]["source"] == "manual"
    assert result["ride"]["id"] is not None


async def test_log_ride_handler_uses_defaults_when_optional_fields_missing(conn) -> None:
    result = await rides_tools.log_ride_handler(
        conn,
        {"provider": "gojek", "amount": 8, "date": "2026-04-20"},
    )
    ride = result["ride"]
    assert ride["currency"] == "SGD"
    assert ride["category"] == "personal"
    assert ride["pickup"] is None
    assert ride["dropoff"] is None


async def test_list_rides_handler_returns_logged_rides(conn) -> None:
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 10, "date": "2026-04-01"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "zig", "amount": 22.75, "date": "2026-04-15"}
    )

    result = await rides_tools.list_rides_handler(conn, {"limit": 10})
    assert [r["provider"] for r in result["rides"]] == ["zig", "grab"]
    assert result["rides"][0]["amount"] == 22.75


async def test_list_rides_handler_handles_no_params(conn) -> None:
    result = await rides_tools.list_rides_handler(conn)
    assert result == {"rides": []}
