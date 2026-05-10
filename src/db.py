"""SQLite persistence layer for the rides plugin (aiosqlite-backed)."""

from __future__ import annotations

import json
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

import aiosqlite

from .types import Budget, Category, Currency, Provider, Ride, RideSource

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

CREATE TABLE IF NOT EXISTS exchange_rates (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    from_currency TEXT NOT NULL,
    to_currency TEXT NOT NULL,
    rate REAL NOT NULL,
    fetched_at TEXT NOT NULL,
    UNIQUE(from_currency, to_currency)
);

CREATE TABLE IF NOT EXISTS budgets (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    currency TEXT NOT NULL UNIQUE,
    monthly_limit_cents INTEGER NOT NULL,
    alert_threshold REAL NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS sync_state (
    id INTEGER PRIMARY KEY CHECK (id = 1),
    last_sync_at TEXT,
    email_sync_enabled INTEGER NOT NULL DEFAULT 0
);
INSERT OR IGNORE INTO sync_state (id, last_sync_at, email_sync_enabled)
VALUES (1, NULL, 0);

CREATE TABLE IF NOT EXISTS sync_logs (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    emails_processed INTEGER NOT NULL,
    rides_created INTEGER NOT NULL,
    errors TEXT
);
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


async def add_ride_if_new(conn: aiosqlite.Connection, ride: Ride) -> int | None:
    """Insert a ride, skipping if its raw_email_id already exists.

    Returns the new id, or None if the row was a duplicate (UNIQUE conflict on
    raw_email_id). Used by the Gmail sync flow so re-runs are idempotent.
    """
    cursor = await conn.execute(
        """
        INSERT OR IGNORE INTO rides (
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
    if cursor.rowcount == 0:
        return None
    return cursor.lastrowid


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


async def get_ride(conn: aiosqlite.Connection, ride_id: int) -> Ride | None:
    """Fetch a single ride by id, or None if it doesn't exist."""
    cursor = await conn.execute("SELECT * FROM rides WHERE id = ?", (ride_id,))
    row = await cursor.fetchone()
    return _row_to_ride(row) if row else None


async def search_rides(
    conn: aiosqlite.Connection,
    *,
    provider: Provider | None = None,
    category: Category | None = None,
    start_date: date | None = None,
    end_date: date | None = None,
    pickup_contains: str | None = None,
    dropoff_contains: str | None = None,
    limit: int = 50,
    offset: int = 0,
) -> list[Ride]:
    """Search rides by any combination of provider, category, date range, and text."""
    clauses: list[str] = []
    args: list[Any] = []
    if provider is not None:
        clauses.append("provider = ?")
        args.append(provider.value)
    if category is not None:
        clauses.append("category = ?")
        args.append(category.value)
    if start_date is not None:
        clauses.append("date >= ?")
        args.append(start_date.isoformat())
    if end_date is not None:
        clauses.append("date <= ?")
        args.append(end_date.isoformat())
    if pickup_contains:
        clauses.append("pickup LIKE ?")
        args.append(f"%{pickup_contains}%")
    if dropoff_contains:
        clauses.append("dropoff LIKE ?")
        args.append(f"%{dropoff_contains}%")

    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
    args.extend([limit, offset])
    cursor = await conn.execute(
        f"SELECT * FROM rides {where} ORDER BY date DESC, id DESC LIMIT ? OFFSET ?",
        tuple(args),
    )
    rows = await cursor.fetchall()
    return [_row_to_ride(r) for r in rows]


# Columns the user may update on an existing ride. Other columns (provider,
# date, source, raw_email_id, etc.) are immutable here — by design, edits are
# corrections to mutable details rather than full re-classifications.
_UPDATABLE_COLUMNS = {
    "category",
    "original_amount_cents",
    "normalized_amount_cents",
    "pickup",
    "dropoff",
}


async def update_ride(
    conn: aiosqlite.Connection, ride_id: int, fields: dict[str, Any]
) -> Ride | None:
    """Update mutable fields on a ride. Sets manually_edited=1. Returns the
    updated ride, or None if no row matched."""
    updates = {k: v for k, v in fields.items() if k in _UPDATABLE_COLUMNS}
    if not updates:
        return await get_ride(conn, ride_id)

    set_clause = ", ".join(f"{col} = ?" for col in updates)
    args = [*updates.values(), 1, ride_id]
    cursor = await conn.execute(
        f"UPDATE rides SET {set_clause}, manually_edited = ? WHERE id = ?",
        tuple(args),
    )
    await conn.commit()
    if cursor.rowcount == 0:
        return None
    return await get_ride(conn, ride_id)


async def delete_ride(conn: aiosqlite.Connection, ride_id: int) -> bool:
    """Delete a ride by id. Returns True if a row was removed."""
    cursor = await conn.execute("DELETE FROM rides WHERE id = ?", (ride_id,))
    await conn.commit()
    return cursor.rowcount > 0


# Maps the user-facing group_by name to a SQL grouping expression. We use
# normalized_amount_cents for SUM so all rides aggregate in a single currency
# once Phase 3 (FX) lands; for now normalized mirrors original.
_GROUP_BY_EXPR = {
    "provider": "provider",
    "category": "category",
    "month": "substr(date, 1, 7)",  # 'YYYY-MM'
}


async def get_cached_rate(
    conn: aiosqlite.Connection, from_currency: Currency, to_currency: Currency
) -> tuple[float, datetime] | None:
    """Return (rate, fetched_at) for a currency pair, or None if not cached."""
    cursor = await conn.execute(
        "SELECT rate, fetched_at FROM exchange_rates "
        "WHERE from_currency = ? AND to_currency = ?",
        (from_currency.value, to_currency.value),
    )
    row = await cursor.fetchone()
    if row is None:
        return None
    return float(row["rate"]), datetime.fromisoformat(row["fetched_at"])


async def upsert_rate(
    conn: aiosqlite.Connection,
    from_currency: Currency,
    to_currency: Currency,
    rate: float,
    fetched_at: datetime,
) -> None:
    """Insert or replace the cached rate for a currency pair."""
    await conn.execute(
        """
        INSERT INTO exchange_rates (from_currency, to_currency, rate, fetched_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(from_currency, to_currency) DO UPDATE SET
            rate = excluded.rate,
            fetched_at = excluded.fetched_at
        """,
        (from_currency.value, to_currency.value, rate, fetched_at.isoformat()),
    )
    await conn.commit()


async def get_budget(
    conn: aiosqlite.Connection, currency: Currency
) -> Budget | None:
    """Return the budget for a currency, or None if unset."""
    cursor = await conn.execute(
        "SELECT currency, monthly_limit_cents, alert_threshold, updated_at "
        "FROM budgets WHERE currency = ?",
        (currency.value,),
    )
    row = await cursor.fetchone()
    if row is None:
        return None
    return Budget(
        currency=Currency(row["currency"]),
        monthly_limit_cents=int(row["monthly_limit_cents"]),
        alert_threshold=float(row["alert_threshold"]),
        updated_at=datetime.fromisoformat(row["updated_at"]),
    )


async def set_budget(
    conn: aiosqlite.Connection,
    *,
    currency: Currency,
    monthly_limit_cents: int,
    alert_threshold: float,
    updated_at: datetime | None = None,
) -> None:
    """Insert or replace the budget for a currency."""
    when = (updated_at or datetime.now(timezone.utc)).isoformat()
    await conn.execute(
        """
        INSERT INTO budgets (currency, monthly_limit_cents, alert_threshold, updated_at)
        VALUES (?, ?, ?, ?)
        ON CONFLICT(currency) DO UPDATE SET
            monthly_limit_cents = excluded.monthly_limit_cents,
            alert_threshold = excluded.alert_threshold,
            updated_at = excluded.updated_at
        """,
        (currency.value, monthly_limit_cents, alert_threshold, when),
    )
    await conn.commit()


async def get_total_spending_cents(
    conn: aiosqlite.Connection,
    *,
    currency: Currency,
    start_date: date,
    end_date: date,
) -> int:
    """Sum normalized_amount_cents over [start_date, end_date] for the given currency.

    Inclusive of both dates. Returns 0 if no rides match.
    """
    cursor = await conn.execute(
        """
        SELECT COALESCE(SUM(normalized_amount_cents), 0) AS total
        FROM rides
        WHERE normalized_currency = ?
          AND date >= ? AND date <= ?
        """,
        (currency.value, start_date.isoformat(), end_date.isoformat()),
    )
    row = await cursor.fetchone()
    assert row is not None
    return int(row["total"])


async def get_stats(
    conn: aiosqlite.Connection,
    *,
    group_by: str,
    start_date: date | None = None,
    end_date: date | None = None,
) -> list[dict[str, Any]]:
    """Aggregate ride spending grouped by provider, category, or month.

    Returns a list of {"group": str, "total_cents": int, "count": int, "currency": str}
    rows. ``currency`` is the normalized currency (single-valued in Phase 1; once
    multiple normalized currencies coexist, callers should narrow by date range).
    """
    if group_by not in _GROUP_BY_EXPR:
        raise ValueError(
            f"group_by must be one of {sorted(_GROUP_BY_EXPR)}, got {group_by!r}"
        )

    expr = _GROUP_BY_EXPR[group_by]
    clauses: list[str] = []
    args: list[Any] = []
    if start_date is not None:
        clauses.append("date >= ?")
        args.append(start_date.isoformat())
    if end_date is not None:
        clauses.append("date <= ?")
        args.append(end_date.isoformat())
    where = f"WHERE {' AND '.join(clauses)}" if clauses else ""

    cursor = await conn.execute(
        f"""
        SELECT {expr} AS grp,
               SUM(normalized_amount_cents) AS total_cents,
               COUNT(*) AS count,
               normalized_currency AS currency
        FROM rides
        {where}
        GROUP BY {expr}
        ORDER BY total_cents DESC
        """,
        tuple(args),
    )
    rows = await cursor.fetchall()
    return [
        {
            "group": row["grp"],
            "total_cents": int(row["total_cents"] or 0),
            "count": int(row["count"]),
            "currency": row["currency"],
        }
        for row in rows
    ]


# --- Gmail sync state ---------------------------------------------------


async def get_sync_state(conn: aiosqlite.Connection) -> dict[str, Any]:
    """Return the singleton sync_state row as a plain dict.

    Keys: ``last_sync_at`` (datetime | None, UTC), ``email_sync_enabled`` (bool).
    """
    cursor = await conn.execute(
        "SELECT last_sync_at, email_sync_enabled FROM sync_state WHERE id = 1"
    )
    row = await cursor.fetchone()
    assert row is not None, "sync_state singleton row missing — init_db should seed it"
    raw_ts = row["last_sync_at"]
    last_sync_at = datetime.fromisoformat(raw_ts) if raw_ts else None
    return {
        "last_sync_at": last_sync_at,
        "email_sync_enabled": bool(row["email_sync_enabled"]),
    }


async def set_email_sync_enabled(conn: aiosqlite.Connection, enabled: bool) -> None:
    await conn.execute(
        "UPDATE sync_state SET email_sync_enabled = ? WHERE id = 1",
        (int(enabled),),
    )
    await conn.commit()


async def update_last_sync_at(conn: aiosqlite.Connection, when: datetime) -> None:
    await conn.execute(
        "UPDATE sync_state SET last_sync_at = ? WHERE id = 1",
        (when.isoformat(),),
    )
    await conn.commit()


async def record_sync_log(
    conn: aiosqlite.Connection,
    *,
    timestamp: datetime,
    emails_processed: int,
    rides_created: int,
    errors: list[str] | None,
) -> None:
    """Append a row to sync_logs. ``errors`` is JSON-encoded or stored as NULL."""
    encoded = json.dumps(errors) if errors else None
    await conn.execute(
        """
        INSERT INTO sync_logs (timestamp, emails_processed, rides_created, errors)
        VALUES (?, ?, ?, ?)
        """,
        (timestamp.isoformat(), emails_processed, rides_created, encoded),
    )
    await conn.commit()
