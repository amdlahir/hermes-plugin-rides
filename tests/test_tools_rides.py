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


def test_search_update_delete_tool_schema_shapes() -> None:
    assert rides_tools.SEARCH_RIDES_TOOL["name"] == "search_rides"
    assert rides_tools.UPDATE_RIDE_TOOL["name"] == "update_ride"
    assert rides_tools.DELETE_RIDE_TOOL["name"] == "delete_ride"
    assert rides_tools.UPDATE_RIDE_TOOL["parameters"]["required"] == ["id"]
    assert rides_tools.DELETE_RIDE_TOOL["parameters"]["required"] == ["id"]


async def test_search_rides_handler_filters_by_provider_and_date(conn) -> None:
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 10, "date": "2026-04-01"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "gojek", "amount": 8, "date": "2026-04-15"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 12, "date": "2026-05-10"}
    )

    result = await rides_tools.search_rides_handler(
        conn,
        {"provider": "grab", "start_date": "2026-04-01", "end_date": "2026-04-30"},
    )
    assert len(result["rides"]) == 1
    assert result["rides"][0]["provider"] == "grab"
    assert result["rides"][0]["date"] == "2026-04-01"


async def test_search_rides_handler_no_params_returns_all(conn) -> None:
    await rides_tools.log_ride_handler(
        conn, {"provider": "zig", "amount": 5, "date": "2026-04-01"}
    )
    result = await rides_tools.search_rides_handler(conn)
    assert len(result["rides"]) == 1


async def test_update_ride_handler_changes_amount_and_category(conn) -> None:
    logged = await rides_tools.log_ride_handler(
        conn,
        {"provider": "grab", "amount": 10, "date": "2026-04-01", "category": "personal"},
    )
    ride_id = logged["ride"]["id"]

    result = await rides_tools.update_ride_handler(
        conn, {"id": ride_id, "amount": 18.25, "category": "work", "pickup": "Newton"}
    )
    assert result["status"] == "updated"
    assert result["ride"]["amount"] == 18.25
    assert result["ride"]["category"] == "work"
    assert result["ride"]["pickup"] == "Newton"


async def test_update_ride_handler_returns_not_found_for_missing_id(conn) -> None:
    result = await rides_tools.update_ride_handler(
        conn, {"id": 999, "category": "work"}
    )
    assert result == {"status": "not_found", "id": 999}


async def test_log_ride_handler_normalizes_non_default_currency_to_sgd(conn) -> None:
    async def fake_fx(_from, _to):
        # USD -> SGD = 1.35
        return 1.35

    result = await rides_tools.log_ride_handler(
        conn,
        {"provider": "grab", "amount": 10.0, "currency": "USD", "date": "2026-04-27"},
        rate_fetcher=fake_fx,
    )
    ride = result["ride"]
    # Original is what the user paid.
    assert ride["amount"] == 10.0
    assert ride["currency"] == "USD"
    # Normalized is in the analytics currency (SGD).
    assert ride["normalized_amount"] == 13.5
    assert ride["normalized_currency"] == "SGD"


async def test_log_ride_handler_default_currency_skips_fetcher(conn) -> None:
    async def boom(_from, _to):
        raise AssertionError("should not fetch FX for SGD->SGD")

    result = await rides_tools.log_ride_handler(
        conn,
        {"provider": "grab", "amount": 12.5, "date": "2026-04-27"},
        rate_fetcher=boom,
    )
    ride = result["ride"]
    assert ride["amount"] == 12.5
    assert ride["normalized_amount"] == 12.5
    assert ride["currency"] == "SGD"
    assert ride["normalized_currency"] == "SGD"


async def test_update_ride_handler_re_normalizes_amount_at_original_currency(conn) -> None:
    async def fake_fx(_from, _to):
        return 1.35

    logged = await rides_tools.log_ride_handler(
        conn,
        {"provider": "grab", "amount": 10.0, "currency": "USD", "date": "2026-04-27"},
        rate_fetcher=fake_fx,
    )
    ride_id = logged["ride"]["id"]

    # Bump amount to 20 USD; normalized must follow at the same FX rate.
    result = await rides_tools.update_ride_handler(
        conn,
        {"id": ride_id, "amount": 20.0},
        rate_fetcher=fake_fx,
    )
    ride = result["ride"]
    assert ride["amount"] == 20.0
    assert ride["currency"] == "USD"
    assert ride["normalized_amount"] == 27.0
    assert ride["normalized_currency"] == "SGD"


async def test_delete_ride_handler_removes_then_reports_not_found(conn) -> None:
    logged = await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 10, "date": "2026-04-01"}
    )
    ride_id = logged["ride"]["id"]

    first = await rides_tools.delete_ride_handler(conn, {"id": ride_id})
    assert first == {"status": "deleted", "id": ride_id}

    second = await rides_tools.delete_ride_handler(conn, {"id": ride_id})
    assert second == {"status": "not_found", "id": ride_id}
