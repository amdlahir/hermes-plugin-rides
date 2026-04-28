"""Tests for the SQLite persistence layer using in-memory aiosqlite."""

from __future__ import annotations

from datetime import date, datetime

import pytest

from src import db
from src.types import Category, Currency, Provider, Ride, RideSource


def _make_ride(
    *,
    provider: Provider = Provider.GRAB,
    amount_cents: int = 1550,
    ride_date: date = date(2026, 4, 27),
    pickup: str | None = "Orchard",
    dropoff: str | None = "Bugis",
    category: Category = Category.PERSONAL,
) -> Ride:
    return Ride(
        provider=provider,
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


async def test_get_ride_returns_none_for_missing_id(conn) -> None:
    assert await db.get_ride(conn, 999) is None


async def test_search_rides_filters_by_provider(conn) -> None:
    await db.add_ride(conn, _make_ride(provider=Provider.GRAB))
    await db.add_ride(conn, _make_ride(provider=Provider.GOJEK))
    await db.add_ride(conn, _make_ride(provider=Provider.ZIG))

    grab_rides = await db.search_rides(conn, provider=Provider.GRAB)
    assert len(grab_rides) == 1
    assert grab_rides[0].provider is Provider.GRAB


async def test_search_rides_filters_by_date_range(conn) -> None:
    for d in (date(2026, 3, 15), date(2026, 4, 1), date(2026, 4, 20), date(2026, 5, 5)):
        await db.add_ride(conn, _make_ride(ride_date=d))

    rides = await db.search_rides(
        conn, start_date=date(2026, 4, 1), end_date=date(2026, 4, 30)
    )
    assert [r.date for r in rides] == [date(2026, 4, 20), date(2026, 4, 1)]


async def test_search_rides_substring_match_on_pickup_and_dropoff(conn) -> None:
    await db.add_ride(conn, _make_ride(pickup="Orchard Road", dropoff="Bugis MRT"))
    await db.add_ride(conn, _make_ride(pickup="Bugis Junction", dropoff="Marina Bay"))
    await db.add_ride(conn, _make_ride(pickup="Tampines", dropoff="Changi"))

    matches = await db.search_rides(conn, pickup_contains="bugis")
    assert len(matches) == 1
    assert matches[0].pickup == "Bugis Junction"

    dropoff_matches = await db.search_rides(conn, dropoff_contains="Bay")
    assert len(dropoff_matches) == 1
    assert dropoff_matches[0].dropoff == "Marina Bay"


async def test_search_rides_combines_filters(conn) -> None:
    await db.add_ride(
        conn, _make_ride(provider=Provider.GRAB, category=Category.WORK)
    )
    await db.add_ride(
        conn, _make_ride(provider=Provider.GRAB, category=Category.PERSONAL)
    )
    await db.add_ride(
        conn, _make_ride(provider=Provider.GOJEK, category=Category.WORK)
    )

    results = await db.search_rides(
        conn, provider=Provider.GRAB, category=Category.WORK
    )
    assert len(results) == 1
    assert results[0].provider is Provider.GRAB
    assert results[0].category is Category.WORK


async def test_update_ride_modifies_fields_and_marks_manually_edited(conn) -> None:
    ride_id = await db.add_ride(conn, _make_ride())

    updated = await db.update_ride(
        conn, ride_id, {"category": "work", "original_amount_cents": 2000,
                        "normalized_amount_cents": 2000, "pickup": "Newton"}
    )
    assert updated is not None
    assert updated.category is Category.WORK
    assert updated.original_amount_cents == 2000
    assert updated.pickup == "Newton"
    assert updated.manually_edited is True


async def test_update_ride_ignores_unknown_columns(conn) -> None:
    ride_id = await db.add_ride(conn, _make_ride())
    # Even with only unknown fields, returns the existing ride unchanged.
    result = await db.update_ride(conn, ride_id, {"provider": "gojek", "id": 99})
    assert result is not None
    assert result.id == ride_id
    assert result.provider is Provider.GRAB
    assert result.manually_edited is False


async def test_update_ride_returns_none_for_missing_id(conn) -> None:
    assert await db.update_ride(conn, 999, {"category": "work"}) is None


async def test_delete_ride_removes_row(conn) -> None:
    ride_id = await db.add_ride(conn, _make_ride())
    assert await db.delete_ride(conn, ride_id) is True
    assert await db.get_ride(conn, ride_id) is None


async def test_delete_ride_returns_false_for_missing_id(conn) -> None:
    assert await db.delete_ride(conn, 999) is False


async def test_get_stats_group_by_provider_sums_amounts_and_counts(conn) -> None:
    await db.add_ride(conn, _make_ride(provider=Provider.GRAB, amount_cents=1000))
    await db.add_ride(conn, _make_ride(provider=Provider.GRAB, amount_cents=1500))
    await db.add_ride(conn, _make_ride(provider=Provider.GOJEK, amount_cents=800))

    rows = await db.get_stats(conn, group_by="provider")
    by_group = {r["group"]: r for r in rows}
    assert by_group["grab"]["total_cents"] == 2500
    assert by_group["grab"]["count"] == 2
    assert by_group["gojek"]["total_cents"] == 800
    assert by_group["gojek"]["count"] == 1
    # Ordered by total_cents desc.
    assert [r["group"] for r in rows] == ["grab", "gojek"]


async def test_get_stats_group_by_category(conn) -> None:
    await db.add_ride(conn, _make_ride(category=Category.WORK, amount_cents=2000))
    await db.add_ride(conn, _make_ride(category=Category.PERSONAL, amount_cents=500))
    await db.add_ride(conn, _make_ride(category=Category.WORK, amount_cents=300))

    rows = await db.get_stats(conn, group_by="category")
    by_group = {r["group"]: r for r in rows}
    assert by_group["work"]["total_cents"] == 2300
    assert by_group["personal"]["total_cents"] == 500


async def test_get_stats_group_by_month(conn) -> None:
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 1), amount_cents=1000))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 27), amount_cents=2000))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 3, 15), amount_cents=500))

    rows = await db.get_stats(conn, group_by="month")
    by_group = {r["group"]: r for r in rows}
    assert by_group["2026-04"]["total_cents"] == 3000
    assert by_group["2026-04"]["count"] == 2
    assert by_group["2026-03"]["total_cents"] == 500


async def test_get_stats_filters_by_date_range(conn) -> None:
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 3, 15), amount_cents=999))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 5), amount_cents=1000))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 4, 25), amount_cents=2000))
    await db.add_ride(conn, _make_ride(ride_date=date(2026, 5, 5), amount_cents=999))

    rows = await db.get_stats(
        conn,
        group_by="provider",
        start_date=date(2026, 4, 1),
        end_date=date(2026, 4, 30),
    )
    assert len(rows) == 1
    assert rows[0]["total_cents"] == 3000
    assert rows[0]["count"] == 2


async def test_get_stats_returns_empty_when_no_rides(conn) -> None:
    assert await db.get_stats(conn, group_by="provider") == []


async def test_get_stats_rejects_invalid_group_by(conn) -> None:
    with pytest.raises(ValueError):
        await db.get_stats(conn, group_by="weekday")


async def test_get_cached_rate_returns_none_when_missing(conn) -> None:
    assert await db.get_cached_rate(conn, Currency.USD, Currency.SGD) is None


async def test_upsert_rate_then_get_cached_rate_roundtrips(conn) -> None:
    fetched = datetime(2026, 4, 27, 12, 0)
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.35, fetched)

    cached = await db.get_cached_rate(conn, Currency.USD, Currency.SGD)
    assert cached is not None
    assert cached[0] == 1.35
    assert cached[1] == fetched


async def test_upsert_rate_overwrites_existing_pair(conn) -> None:
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.30, datetime(2026, 4, 25))
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.40, datetime(2026, 4, 27))

    cached = await db.get_cached_rate(conn, Currency.USD, Currency.SGD)
    assert cached is not None
    assert cached[0] == 1.40
    assert cached[1] == datetime(2026, 4, 27)


async def test_get_budget_returns_none_when_unset(conn) -> None:
    assert await db.get_budget(conn, Currency.SGD) is None


async def test_set_budget_then_get_budget_roundtrips(conn) -> None:
    await db.set_budget(
        conn,
        currency=Currency.SGD,
        monthly_limit_cents=20000,
        alert_threshold=0.8,
    )
    budget = await db.get_budget(conn, Currency.SGD)
    assert budget is not None
    assert budget.currency is Currency.SGD
    assert budget.monthly_limit_cents == 20000
    assert budget.alert_threshold == 0.8


async def test_set_budget_upserts_existing_row(conn) -> None:
    await db.set_budget(
        conn, currency=Currency.SGD, monthly_limit_cents=10000, alert_threshold=0.5
    )
    await db.set_budget(
        conn, currency=Currency.SGD, monthly_limit_cents=30000, alert_threshold=0.9
    )
    budget = await db.get_budget(conn, Currency.SGD)
    assert budget is not None
    assert budget.monthly_limit_cents == 30000
    assert budget.alert_threshold == 0.9
