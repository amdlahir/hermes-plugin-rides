"""Tests for the ride_spending_stats tool handler."""

from __future__ import annotations

import pytest

from src import db
from src.tools import rides as rides_tools
from src.tools import stats as stats_tools


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


def test_ride_spending_stats_tool_schema_shape() -> None:
    schema = stats_tools.RIDE_SPENDING_STATS_TOOL
    assert schema["name"] == "ride_spending_stats"
    params = schema["parameters"]
    assert params["required"] == ["group_by"]
    assert set(params["properties"]["group_by"]["enum"]) == {
        "provider",
        "category",
        "month",
    }


async def test_ride_spending_stats_handler_groups_by_provider(conn) -> None:
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 10, "date": "2026-04-01"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 15.50, "date": "2026-04-15"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "gojek", "amount": 8, "date": "2026-04-20"}
    )

    result = await stats_tools.ride_spending_stats_handler(conn, {"group_by": "provider"})
    assert result["group_by"] == "provider"
    assert result["total"] == 33.50
    assert result["ride_count"] == 3

    by_group = {g["group"]: g for g in result["groups"]}
    assert by_group["grab"]["total"] == 25.50
    assert by_group["grab"]["count"] == 2
    assert by_group["gojek"]["total"] == 8.0


async def test_ride_spending_stats_handler_groups_by_month_with_date_range(conn) -> None:
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 5, "date": "2026-03-20"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 10, "date": "2026-04-05"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "gojek", "amount": 20, "date": "2026-04-25"}
    )

    result = await stats_tools.ride_spending_stats_handler(
        conn,
        {"group_by": "month", "start_date": "2026-04-01", "end_date": "2026-04-30"},
    )
    assert result["ride_count"] == 2
    assert result["total"] == 30.0
    assert len(result["groups"]) == 1
    assert result["groups"][0]["group"] == "2026-04"


async def test_ride_spending_stats_handler_returns_empty_when_no_data(conn) -> None:
    result = await stats_tools.ride_spending_stats_handler(conn, {"group_by": "category"})
    assert result == {"group_by": "category", "groups": [], "total": 0.0, "ride_count": 0}
