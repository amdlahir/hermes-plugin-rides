"""Tests for sync_state singleton and sync_logs table."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src import db


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


async def test_init_db_seeds_singleton_sync_state_row(conn) -> None:
    state = await db.get_sync_state(conn)
    assert state == {"last_sync_at": None, "email_sync_enabled": False}


async def test_init_db_is_idempotent_for_sync_state(conn) -> None:
    """Reopening must not duplicate or overwrite the singleton row."""
    await db.set_email_sync_enabled(conn, True)
    await db.update_last_sync_at(conn, datetime(2026, 1, 2, tzinfo=timezone.utc))

    # Re-running the schema script (as init_db does) must not reset the row.
    await conn.executescript(db.SCHEMA)
    await conn.commit()

    state = await db.get_sync_state(conn)
    assert state["email_sync_enabled"] is True
    assert state["last_sync_at"] == datetime(2026, 1, 2, tzinfo=timezone.utc)


async def test_set_email_sync_enabled_toggles_flag(conn) -> None:
    await db.set_email_sync_enabled(conn, True)
    assert (await db.get_sync_state(conn))["email_sync_enabled"] is True

    await db.set_email_sync_enabled(conn, False)
    assert (await db.get_sync_state(conn))["email_sync_enabled"] is False


async def test_update_last_sync_at_advances_watermark(conn) -> None:
    ts = datetime(2026, 5, 1, 12, 30, tzinfo=timezone.utc)
    await db.update_last_sync_at(conn, ts)
    assert (await db.get_sync_state(conn))["last_sync_at"] == ts


async def test_record_sync_log_inserts_a_row(conn) -> None:
    when = datetime(2026, 5, 1, 12, 30, tzinfo=timezone.utc)
    await db.record_sync_log(
        conn, timestamp=when, emails_processed=10, rides_created=8, errors=None
    )

    cur = await conn.execute(
        "SELECT timestamp, emails_processed, rides_created, errors FROM sync_logs"
    )
    rows = await cur.fetchall()
    assert len(rows) == 1
    assert rows[0]["emails_processed"] == 10
    assert rows[0]["rides_created"] == 8
    assert rows[0]["errors"] is None


async def test_record_sync_log_serializes_errors_as_json(conn) -> None:
    when = datetime(2026, 5, 1, tzinfo=timezone.utc)
    await db.record_sync_log(
        conn,
        timestamp=when,
        emails_processed=2,
        rides_created=1,
        errors=["bad msg id 1", "parse failed for 2"],
    )

    cur = await conn.execute("SELECT errors FROM sync_logs")
    row = await cur.fetchone()
    assert row is not None
    import json

    assert json.loads(row["errors"]) == ["bad msg id 1", "parse failed for 2"]


async def test_record_sync_log_appends_in_order(conn) -> None:
    for i in range(3):
        await db.record_sync_log(
            conn,
            timestamp=datetime(2026, 5, 1 + i, tzinfo=timezone.utc),
            emails_processed=i,
            rides_created=i,
            errors=None,
        )

    cur = await conn.execute(
        "SELECT emails_processed FROM sync_logs ORDER BY id ASC"
    )
    rows = await cur.fetchall()
    assert [r["emails_processed"] for r in rows] == [0, 1, 2]
