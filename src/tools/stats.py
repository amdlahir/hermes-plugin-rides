"""Spending analytics tool: ride_spending_stats.

Aggregates rides by provider / category / month, with an optional date range.
Uses normalized_amount_cents so totals stay comparable once Phase 3 (FX) lands;
in Phase 1/2 normalized mirrors original.
"""

from __future__ import annotations

from datetime import date
from typing import Any

import aiosqlite

from src import db

_VALID_GROUP_BY = ("provider", "category", "month")

RIDE_SPENDING_STATS_TOOL: dict[str, Any] = {
    "name": "ride_spending_stats",
    "description": (
        "Summarize ride spending grouped by provider, category, or month. "
        "Optionally restrict to a date range (inclusive). Amounts are returned "
        "in major currency units (e.g. dollars), not cents."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "group_by": {
                "type": "string",
                "enum": list(_VALID_GROUP_BY),
                "description": "How to bucket the totals.",
            },
            "start_date": {"type": "string", "description": "ISO date (inclusive)."},
            "end_date": {"type": "string", "description": "ISO date (inclusive)."},
        },
        "required": ["group_by"],
    },
}


async def ride_spending_stats_handler(
    conn: aiosqlite.Connection, params: dict[str, Any]
) -> dict[str, Any]:
    group_by = params["group_by"]
    start = date.fromisoformat(params["start_date"]) if params.get("start_date") else None
    end = date.fromisoformat(params["end_date"]) if params.get("end_date") else None

    rows = await db.get_stats(conn, group_by=group_by, start_date=start, end_date=end)

    groups = [
        {
            "group": row["group"],
            "total": row["total_cents"] / 100,
            "currency": row["currency"],
            "count": row["count"],
        }
        for row in rows
    ]
    total_cents = sum(row["total_cents"] for row in rows)
    return {
        "group_by": group_by,
        "groups": groups,
        "total": total_cents / 100,
        "ride_count": sum(row["count"] for row in rows),
    }
