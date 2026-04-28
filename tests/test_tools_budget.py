"""Tests for the budget tool handlers: set_ride_budget + get_budget_status."""

from __future__ import annotations

from datetime import date

import pytest

from src import db
from src.tools import budget as budget_tools
from src.tools import rides as rides_tools


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


def test_set_ride_budget_tool_schema_shape() -> None:
    schema = budget_tools.SET_RIDE_BUDGET_TOOL
    assert schema["name"] == "set_ride_budget"
    params = schema["parameters"]
    assert params["required"] == ["monthly_limit"]
    assert "alert_threshold" in params["properties"]
    assert "currency" in params["properties"]


def test_get_budget_status_tool_schema_shape() -> None:
    schema = budget_tools.GET_BUDGET_STATUS_TOOL
    assert schema["name"] == "get_budget_status"
    # No required params — agent can call without arguments.
    assert schema["parameters"].get("required", []) == []


async def test_set_ride_budget_persists_in_dollars_to_cents(conn) -> None:
    result = await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 250.50, "alert_threshold": 0.75}
    )
    assert result["status"] == "set"
    assert result["budget"]["monthly_limit"] == 250.50
    assert result["budget"]["alert_threshold"] == 0.75
    assert result["budget"]["currency"] == "SGD"

    stored = await db.get_budget(conn, db.Currency.SGD)
    assert stored is not None
    assert stored.monthly_limit_cents == 25050


async def test_set_ride_budget_defaults_alert_threshold(conn) -> None:
    result = await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 200}
    )
    assert result["budget"]["alert_threshold"] == 0.8


async def test_get_budget_status_when_no_budget_set(conn) -> None:
    result = await budget_tools.get_budget_status_handler(conn, {})
    assert result == {"status": "no_budget", "currency": "SGD"}


async def test_get_budget_status_under_threshold(conn) -> None:
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 200, "alert_threshold": 0.8}
    )
    # Log a ride in the current month — pin the month via today=...
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 50, "date": "2026-04-10"}
    )

    result = await budget_tools.get_budget_status_handler(
        conn, {"today": "2026-04-28"}
    )
    assert result["status"] == "ok"
    assert result["currency"] == "SGD"
    assert result["monthly_limit"] == 200.0
    assert result["spent"] == 50.0
    assert result["remaining"] == 150.0
    assert result["percentage"] == pytest.approx(0.25)
    assert result["alert"] is False
    assert result["month"] == "2026-04"


async def test_get_budget_status_alerts_when_threshold_crossed(conn) -> None:
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 200, "alert_threshold": 0.8}
    )
    # 85% of 200 = 170
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 170, "date": "2026-04-15"}
    )

    result = await budget_tools.get_budget_status_handler(
        conn, {"today": "2026-04-28"}
    )
    assert result["spent"] == 170.0
    assert result["remaining"] == 30.0
    assert result["percentage"] == pytest.approx(0.85)
    assert result["alert"] is True
    assert result["status"] == "alert"


async def test_get_budget_status_over_budget(conn) -> None:
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 100}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 120, "date": "2026-04-15"}
    )

    result = await budget_tools.get_budget_status_handler(
        conn, {"today": "2026-04-28"}
    )
    assert result["status"] == "over_budget"
    assert result["spent"] == 120.0
    assert result["remaining"] == -20.0
    assert result["percentage"] == pytest.approx(1.2)
    assert result["alert"] is True


async def test_get_budget_status_excludes_other_months(conn) -> None:
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 200}
    )
    # Last month and next month rides should be excluded.
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 999, "date": "2026-03-15"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 999, "date": "2026-05-01"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 50, "date": "2026-04-10"}
    )

    result = await budget_tools.get_budget_status_handler(
        conn, {"today": "2026-04-28"}
    )
    assert result["spent"] == 50.0


async def test_get_budget_status_handles_year_end_month(conn) -> None:
    """December rides should aggregate cleanly without year rollover bugs."""
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 100}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 30, "date": "2026-12-15"}
    )
    await rides_tools.log_ride_handler(
        conn, {"provider": "grab", "amount": 999, "date": "2027-01-02"}
    )

    result = await budget_tools.get_budget_status_handler(
        conn, {"today": "2026-12-31"}
    )
    assert result["spent"] == 30.0
    assert result["month"] == "2026-12"


async def test_get_budget_status_uses_today_default(conn) -> None:
    """Without an explicit today param, status uses real current date."""
    await budget_tools.set_ride_budget_handler(
        conn, {"monthly_limit": 50}
    )
    today = date.today()
    await rides_tools.log_ride_handler(
        conn,
        {"provider": "grab", "amount": 10, "date": today.isoformat()},
    )

    result = await budget_tools.get_budget_status_handler(conn, {})
    assert result["spent"] == 10.0
    assert result["month"] == today.strftime("%Y-%m")
