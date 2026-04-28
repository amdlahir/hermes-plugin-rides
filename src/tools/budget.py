"""Monthly ride budget tools: set_ride_budget + get_budget_status.

Budgets are stored in the user's normalized currency (default SGD). Status is
computed by summing the current month's normalized ride spending and comparing
it to the configured monthly limit + alert threshold.
"""

from __future__ import annotations

import calendar
from datetime import date
from typing import Any

import aiosqlite

from src import db
from src.types import Currency

# Same default as the rides tool — single source of truth would be nicer once
# we add a real config layer (Phase 5/6 territory).
DEFAULT_CURRENCY = Currency.SGD
DEFAULT_ALERT_THRESHOLD = 0.8

SET_RIDE_BUDGET_TOOL: dict[str, Any] = {
    "name": "set_ride_budget",
    "description": (
        "Set or update the monthly ride spending budget. Amount is in major "
        "currency units (e.g. dollars). alert_threshold is the fraction of the "
        "limit at which an alert is raised (default 0.8 = 80%)."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "monthly_limit": {
                "type": "number",
                "description": "Monthly spending limit in major currency units.",
            },
            "alert_threshold": {
                "type": "number",
                "minimum": 0.0,
                "maximum": 1.0,
                "default": DEFAULT_ALERT_THRESHOLD,
            },
            "currency": {
                "type": "string",
                "enum": [c.value for c in Currency],
                "default": DEFAULT_CURRENCY.value,
            },
        },
        "required": ["monthly_limit"],
    },
}

GET_BUDGET_STATUS_TOOL: dict[str, Any] = {
    "name": "get_budget_status",
    "description": (
        "Return the user's current-month ride spending against the configured "
        "monthly budget. Reports spent, remaining, percentage, and an alert "
        "flag when spending crosses the configured threshold."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "currency": {
                "type": "string",
                "enum": [c.value for c in Currency],
                "default": DEFAULT_CURRENCY.value,
            },
            "today": {
                "type": "string",
                "description": (
                    "ISO date used to determine the current month. "
                    "Defaults to the actual current date; useful for testing."
                ),
            },
        },
    },
}


def _to_cents(amount: float | int) -> int:
    return int(round(float(amount) * 100))


async def set_ride_budget_handler(
    conn: aiosqlite.Connection, params: dict[str, Any]
) -> dict[str, Any]:
    currency = Currency(params.get("currency", DEFAULT_CURRENCY.value))
    monthly_limit_cents = _to_cents(params["monthly_limit"])
    alert_threshold = float(params.get("alert_threshold", DEFAULT_ALERT_THRESHOLD))

    await db.set_budget(
        conn,
        currency=currency,
        monthly_limit_cents=monthly_limit_cents,
        alert_threshold=alert_threshold,
    )
    return {
        "status": "set",
        "budget": {
            "monthly_limit": monthly_limit_cents / 100,
            "currency": currency.value,
            "alert_threshold": alert_threshold,
        },
    }


def _month_bounds(today: date) -> tuple[date, date]:
    """Return inclusive [first_of_month, last_of_month] for ``today``."""
    last_day = calendar.monthrange(today.year, today.month)[1]
    return date(today.year, today.month, 1), date(today.year, today.month, last_day)


async def get_budget_status_handler(
    conn: aiosqlite.Connection, params: dict[str, Any] | None = None
) -> dict[str, Any]:
    params = params or {}
    currency = Currency(params.get("currency", DEFAULT_CURRENCY.value))
    today = (
        date.fromisoformat(params["today"]) if params.get("today") else date.today()
    )

    budget = await db.get_budget(conn, currency)
    if budget is None:
        return {"status": "no_budget", "currency": currency.value}

    month_start, month_end = _month_bounds(today)
    spent_cents = await db.get_total_spending_cents(
        conn, currency=currency, start_date=month_start, end_date=month_end
    )

    limit_cents = budget.monthly_limit_cents
    percentage = spent_cents / limit_cents if limit_cents > 0 else 0.0
    alert = percentage >= budget.alert_threshold

    if spent_cents > limit_cents:
        status = "over_budget"
    elif alert:
        status = "alert"
    else:
        status = "ok"

    return {
        "status": status,
        "currency": currency.value,
        "month": today.strftime("%Y-%m"),
        "monthly_limit": limit_cents / 100,
        "spent": spent_cents / 100,
        "remaining": (limit_cents - spent_cents) / 100,
        "percentage": percentage,
        "alert_threshold": budget.alert_threshold,
        "alert": alert,
    }
