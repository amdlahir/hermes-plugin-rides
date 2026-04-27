"""SQLite persistence layer for the rides plugin (aiosqlite-backed)."""

from __future__ import annotations

from datetime import date, datetime
from pathlib import Path
from typing import Any

import aiosqlite

from src.types import Category, Currency, Provider, Ride, RideSource

SCHEMA = """
CREATE TABLE IF NOT EXISTS rides (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    provider TEXT NOT NULL,
    original_amount_cents INTEGER NOT NULL,
    original_currency TEXT NOT NULL,
    normalized_amount_cents INTEGER NOT NULL,
    normalized_currency TEXT NOT NULL,
    date TEXT NOT NULL,
    pickup TEXT,
    dropoff TEXT,
    category TEXT NOT NULL,
    source TEXT NOT NULL,
    raw_email_id TEXT UNIQUE,
    confidence REAL,
    manually_edited INTEGER NOT NULL DEFAULT 0,
    created_at TEXT NOT NULL DEFAULT (CURRENT_TIMESTAMP)
);
CREATE INDEX IF NOT EXISTS idx_rides_date ON rides(date DESC);
CREATE INDEX IF NOT EXISTS idx_rides_provider ON rides(provider);
"""


async def init_db(db_path: str | Path) -> aiosqlite.Connection:
    """Open and initialize the rides database, creating parent dirs as needed."""
    if isinstance(db_path, Path) or (isinstance(db_path, str) and db_path != ":memory:"):
        Path(db_path).parent.mkdir(parents=True, exist_ok=True)
    conn = await aiosqlite.connect(db_path)
    conn.row_factory = aiosqlite.Row
    await conn.executescript(SCHEMA)
    await conn.commit()
    return conn


async def add_ride(conn: aiosqlite.Connection, ride: Ride) -> int:
    """Insert a ride and return its new id."""
    cursor = await conn.execute(
        """
        INSERT INTO rides (
            provider, original_amount_cents, original_currency,
            normalized_amount_cents, normalized_currency,
            date, pickup, dropoff, category, source,
            raw_email_id, confidence, manually_edited
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
        """,
        (
            ride.provider.value,
            ride.original_amount_cents,
            ride.original_currency.value,
            ride.normalized_amount_cents,
            ride.normalized_currency.value,
            ride.date.isoformat(),
            ride.pickup,
            ride.dropoff,
            ride.category.value,
            ride.source.value,
            ride.raw_email_id,
            ride.confidence,
            int(ride.manually_edited),
        ),
    )
    await conn.commit()
    new_id = cursor.lastrowid
    assert new_id is not None
    return new_id


def _row_to_ride(row: Any) -> Ride:
    created_raw = row["created_at"]
    created_at: datetime | None = None
    if created_raw:
        # SQLite CURRENT_TIMESTAMP yields "YYYY-MM-DD HH:MM:SS"
        created_at = datetime.fromisoformat(str(created_raw).replace(" ", "T"))
    return Ride(
        id=row["id"],
        provider=Provider(row["provider"]),
        original_amount_cents=row["original_amount_cents"],
        original_currency=Currency(row["original_currency"]),
        normalized_amount_cents=row["normalized_amount_cents"],
        normalized_currency=Currency(row["normalized_currency"]),
        date=date.fromisoformat(row["date"]),
        pickup=row["pickup"],
        dropoff=row["dropoff"],
        category=Category(row["category"]),
        source=RideSource(row["source"]),
        raw_email_id=row["raw_email_id"],
        confidence=row["confidence"],
        manually_edited=bool(row["manually_edited"]),
        created_at=created_at,
    )


async def list_rides(
    conn: aiosqlite.Connection, *, limit: int = 10, offset: int = 0
) -> list[Ride]:
    """Return rides ordered by date desc (most recent first), then id desc."""
    cursor = await conn.execute(
        "SELECT * FROM rides ORDER BY date DESC, id DESC LIMIT ? OFFSET ?",
        (limit, offset),
    )
    rows = await cursor.fetchall()
    return [_row_to_ride(r) for r in rows]
