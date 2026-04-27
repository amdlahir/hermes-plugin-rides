"""Tests for currency.py: cache TTL, stale fallback, conversion math."""

from __future__ import annotations

from datetime import datetime, timedelta

import pytest

from src import currency, db
from src.types import Currency


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


async def test_get_rate_same_currency_returns_one_without_fetching(conn) -> None:
    calls: list[tuple[Currency, Currency]] = []

    async def never(_a: Currency, _b: Currency) -> float:
        calls.append((_a, _b))
        return 99.0

    rate = await currency.get_rate(conn, Currency.SGD, Currency.SGD, fetcher=never)
    assert rate == 1.0
    assert calls == []


async def test_get_rate_cache_miss_fetches_and_caches(conn) -> None:
    async def fake(_a: Currency, _b: Currency) -> float:
        return 1.35

    rate = await currency.get_rate(
        conn, Currency.USD, Currency.SGD, fetcher=fake, now=datetime(2026, 4, 27, 12, 0)
    )
    assert rate == 1.35

    cached = await db.get_cached_rate(conn, Currency.USD, Currency.SGD)
    assert cached is not None
    assert cached[0] == 1.35


async def test_get_rate_cache_hit_skips_fetcher(conn) -> None:
    now = datetime(2026, 4, 27, 12, 0)
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.40, now)

    async def boom(_a: Currency, _b: Currency) -> float:
        raise AssertionError("fetcher should not be called on a fresh cache hit")

    rate = await currency.get_rate(
        conn,
        Currency.USD,
        Currency.SGD,
        fetcher=boom,
        now=now + timedelta(hours=1),
    )
    assert rate == 1.40


async def test_get_rate_stale_cache_triggers_refetch(conn) -> None:
    old = datetime(2026, 4, 26, 12, 0)
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.30, old)

    async def fresh(_a: Currency, _b: Currency) -> float:
        return 1.45

    rate = await currency.get_rate(
        conn,
        Currency.USD,
        Currency.SGD,
        fetcher=fresh,
        # 25h after the cached entry — stale.
        now=old + timedelta(hours=25),
    )
    assert rate == 1.45


async def test_get_rate_stale_cache_falls_back_when_fetch_fails(conn) -> None:
    old = datetime(2026, 4, 26, 12, 0)
    await db.upsert_rate(conn, Currency.USD, Currency.SGD, 1.30, old)

    async def broken(_a: Currency, _b: Currency) -> float:
        raise RuntimeError("network down")

    rate = await currency.get_rate(
        conn,
        Currency.USD,
        Currency.SGD,
        fetcher=broken,
        now=old + timedelta(hours=48),
    )
    # Returns the stale value rather than raising.
    assert rate == 1.30


async def test_get_rate_raises_when_no_cache_and_fetch_fails(conn) -> None:
    async def broken(_a: Currency, _b: Currency) -> float:
        raise RuntimeError("network down")

    with pytest.raises(RuntimeError):
        await currency.get_rate(conn, Currency.USD, Currency.SGD, fetcher=broken)


async def test_convert_amount_cents_same_currency_is_identity(conn) -> None:
    async def boom(_a: Currency, _b: Currency) -> float:
        raise AssertionError("should not fetch for same-currency conversion")

    cents = await currency.convert_amount_cents(
        conn, 1234, Currency.SGD, Currency.SGD, fetcher=boom
    )
    assert cents == 1234


async def test_convert_amount_cents_uses_rate_and_rounds(conn) -> None:
    async def fake(_a: Currency, _b: Currency) -> float:
        return 1.357  # USD -> SGD

    # 100 USD cents * 1.357 = 135.7 SGD cents -> rounds to 136.
    cents = await currency.convert_amount_cents(
        conn, 100, Currency.USD, Currency.SGD, fetcher=fake
    )
    assert cents == 136
