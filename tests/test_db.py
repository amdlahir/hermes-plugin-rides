"""Tests for the SQLite persistence layer using in-memory aiosqlite."""

from __future__ import annotations

from datetime import date

import pytest

from src import db
from src.types import Category, Currency, Provider, Ride, RideSource


def _make_ride(
    *,
    amount_cents: int = 1550,
    ride_date: date = date(2026, 4, 27),
    pickup: str | None = "Orchard",
    dropoff: str | None = "Bugis",
    category: Category = Category.PERSONAL,
) -> Ride:
    return Ride(
        provider=Provider.GRAB,
        original_amount_cents=amount_cents,
        original_currency=Currency.SGD,
        normalized_amount_cents=amount_cents,
        normalized_currency=Currency.SGD,
        date=ride_date,
        pickup=pickup,
        dropoff=dropoff,
        category=category,
        source=RideSource.MANUAL,
    )


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


async def test_init_db_creates_rides_table(conn) -> None:
    cursor = await conn.execute(
        "SELECT name FROM sqlite_master WHERE type='table' AND name='rides'"
    )
    assert await cursor.fetchone() is not None


async def test_add_ride_returns_id_and_persists(conn) -> None:
    ride_id = await db.add_ride(conn, _make_ride())
    assert ride_id == 1

    rides = await db.list_rides(conn)
    assert len(rides) == 1
    saved = rides[0]
    assert saved.id == ride_id
    assert saved.provider is Provider.GRAB
    assert saved.original_amount_cents == 1550
    assert saved.pickup == "Orchard"
    assert saved.dropoff == "Bugis"
    assert saved.category is Category.PERSONAL
    assert saved.source is RideSource.MANUAL
    assert saved.created_at is not None


async def test_list_rides_orders_by_date_desc(conn) -> None:
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 1)))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 27)))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 15)))

    rides = await db.list_rides(conn)
    assert [r.date for r in rides] == [
        date(2026, 4, 27),
        date(2026, 4, 15),
        date(2026, 4, 1),
    ]


async def test_list_rides_respects_limit_and_offset(conn) -> None:
    for d in (date(2026, 4, 1), date(2026, 4, 2), date(2026, 4, 3)):
        await db.add_ride(conn, _make_ride(ride_date=d))

    page1 = await db.list_rides(conn, limit=2, offset=0)
    page2 = await db.list_rides(conn, limit=2, offset=2)
    assert [r.date for r in page1] == [date(2026, 4, 3), date(2026, 4, 2)]
    assert [r.date for r in page2] == [date(2026, 4, 1)]
