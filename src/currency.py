"""Exchange rate lookups: live Frankfurter API + 24h DB cache + stale fallback.

The fetcher is injectable so tests don't need network access and the rest of
the plugin can swap in a different provider without touching call sites.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime, timedelta, timezone

import aiosqlite
import httpx

from src import db
from src.types import Currency

CACHE_TTL = timedelta(hours=24)
FRANKFURTER_BASE = "https://api.frankfurter.dev/v1"

RateFetcher = Callable[[Currency, Currency], Awaitable[float]]


async def fetch_rate_from_api(from_currency: Currency, to_currency: Currency) -> float:
    """Fetch a live rate from the Frankfurter API. Raises on HTTP error."""
    async with httpx.AsyncClient(timeout=10.0) as client:
        resp = await client.get(
            f"{FRANKFURTER_BASE}/latest",
            params={"base": from_currency.value, "symbols": to_currency.value},
        )
        resp.raise_for_status()
        data = resp.json()
        return float(data["rates"][to_currency.value])


async def get_rate(
    conn: aiosqlite.Connection,
    from_currency: Currency,
    to_currency: Currency,
    *,
    fetcher: RateFetcher = fetch_rate_from_api,
    now: datetime | None = None,
) -> float:
    """Return the rate to convert ``from_currency`` to ``to_currency``.

    Uses a cached value if it's under 24h old. Otherwise fetches a fresh rate
    and caches it. If the live fetch fails and a stale rate exists, returns the
    stale value rather than raising — better to be slightly off than to block
    a ride log on a transient network error.
    """
    if from_currency == to_currency:
        return 1.0

    current_time = now or datetime.now(timezone.utc)
    cached = await db.get_cached_rate(conn, from_currency, to_currency)
    if cached is not None:
        rate, fetched_at = cached
        if current_time - fetched_at < CACHE_TTL:
            return rate

    try:
        rate = await fetcher(from_currency, to_currency)
    except Exception:
        if cached is not None:
            return cached[0]
        raise

    await db.upsert_rate(conn, from_currency, to_currency, rate, current_time)
    return rate


async def convert_amount_cents(
    conn: aiosqlite.Connection,
    amount_cents: int,
    from_currency: Currency,
    to_currency: Currency,
    *,
    fetcher: RateFetcher = fetch_rate_from_api,
) -> int:
    """Convert an integer cent amount across currencies, rounding to whole cents."""
    if from_currency == to_currency:
        return amount_cents
    rate = await get_rate(conn, from_currency, to_currency, fetcher=fetcher)
    return int(round(amount_cents * rate))
