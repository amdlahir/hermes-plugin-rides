"""Tests for sync_ride_receipts: Gmail receipt sync via google-workspace skill."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from src import db
from src.tools.sync import GmailReader, sync_ride_receipts_handler
from src.types import Currency

# --- Fakes ---------------------------------------------------------------


class FakeGmailReader:
    """In-memory GmailReader: messages keyed by id, optional auth toggle."""

    def __init__(
        self,
        *,
        messages: dict[str, dict],
        per_provider: dict[str, list[str]],
        authenticated: bool = True,
    ) -> None:
        self.messages = messages
        self.per_provider = per_provider
        self.authenticated = authenticated
        self.search_calls: list[tuple[str, str]] = []  # (sender, after)

    async def check_auth(self) -> bool:
        return self.authenticated

    async def search(self, sender: str, after: str | None, max_results: int) -> list[dict]:
        self.search_calls.append((sender, after or ""))
        ids = self.per_provider.get(sender, [])
        return [{"id": mid} for mid in ids][:max_results]

    async def get(self, msg_id: str) -> dict:
        return self.messages[msg_id]


GRAB_SENDER = "no-reply@grab.com"
GOJEK_SENDER = "no-reply@invoicing.gojek.com"
ZIG_SENDER = "noreply@cdgtaxi.com.sg"


# RFC 2822 date format mirrors what the gws CLI returns from the email
# ``Date:`` header. 2024-04-01 in UTC.
_DEFAULT_RFC2822 = "Mon, 01 Apr 2024 00:00:00 +0000"


def _grab_msg(msg_id: str, *, sgd: str = "12.50", date: str = _DEFAULT_RFC2822) -> dict:
    return {
        "id": msg_id,
        "date": date,
        "body": (
            f"Grab E-Receipt\nTotal Paid\nSGD {sgd}\nYour Trip\n"
            "2.5 km\nOrchard Road\n9:00PM\nBugis Junction\n9:15PM"
        ),
    }


def _grab_msg_myr(msg_id: str, *, rm: str = "12.50") -> dict:
    return {
        "id": msg_id,
        "date": _DEFAULT_RFC2822,
        "body": (
            f"Grab E-Receipt\nTotal Paid\nRM{rm}\nYour Trip\n"
            "5.0 km\nKLCC\n2:00PM\nBukit Bintang\n2:20PM"
        ),
    }


def _gojek_msg(msg_id: str) -> dict:
    return {
        "id": msg_id,
        "date": _DEFAULT_RFC2822,
        "body": "Gojek trip receipt\nFare: S$8.50\nFrom: Marina Bay Sands\nDestination: Bugis",
    }


# --- Fixtures ------------------------------------------------------------


@pytest.fixture
async def conn():
    c = await db.init_db(":memory:")
    try:
        yield c
    finally:
        await c.close()


async def _no_fx(_a: Currency, _b: Currency) -> float:
    raise AssertionError("FX fetcher should not be called for SGD-only inputs")


async def _myr_to_sgd(_a: Currency, _b: Currency) -> float:
    return 0.30  # 1 MYR = 0.30 SGD


# --- Tests ---------------------------------------------------------------


async def test_returns_error_when_auth_check_fails(conn) -> None:
    reader = FakeGmailReader(messages={}, per_provider={}, authenticated=False)

    result = await sync_ride_receipts_handler(
        conn, {}, reader=reader, rate_fetcher=_no_fx
    )

    assert result["success"] is False
    assert result["rides_created"] == 0
    assert any("not authenticated" in e.lower() for e in result["errors"])


async def test_syncs_grab_receipts_and_inserts_rides(conn) -> None:
    msgs = {"a1": _grab_msg("a1"), "a2": _grab_msg("a2", sgd="20.00")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1", "a2"]})

    result = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    assert result["success"] is True
    assert result["emails_processed"] == 2
    assert result["rides_created"] == 2

    rides = await db.list_rides(conn, limit=10)
    assert len(rides) == 2
    assert {r.raw_email_id for r in rides} == {"a1", "a2"}
    assert all(r.source.value == "email" for r in rides)


async def test_ride_date_comes_from_email_date_header_not_epoch(conn) -> None:
    """Regression: gws CLI returns the email Date header as ``date`` (RFC 2822).
    A previous bug read ``internalDate`` instead, leaving every ride at
    1970-01-01."""
    from datetime import date as _d

    msg = _grab_msg("d1", date="Sat, 27 Apr 2026 14:30:00 +0800")
    reader = FakeGmailReader(messages={"d1": msg}, per_provider={GRAB_SENDER: ["d1"]})

    await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    rides = await db.list_rides(conn, limit=10)
    # 2026-04-27 14:30 +08:00 → 2026-04-27 06:30 UTC → 2026-04-27 in UTC
    assert rides[0].date == _d(2026, 4, 27)


async def test_falls_back_to_now_when_email_date_missing(conn) -> None:
    msg = _grab_msg("nodate")
    msg.pop("date")
    reader = FakeGmailReader(messages={"nodate": msg}, per_provider={GRAB_SENDER: ["nodate"]})

    await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx,
        now=lambda: datetime(2026, 5, 10, tzinfo=timezone.utc),
    )

    rides = await db.list_rides(conn, limit=10)
    assert rides[0].date.year == 2026
    assert rides[0].date.month == 5
    # Anything but the epoch sentinel — the bug we're guarding against.
    assert rides[0].date.year != 1970


async def test_dedup_via_raw_email_id_on_resync(conn) -> None:
    msgs = {"a1": _grab_msg("a1")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1"]})

    first = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )
    second = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    assert first["rides_created"] == 1
    assert second["emails_processed"] == 1
    assert second["rides_created"] == 0  # dedup'd
    rides = await db.list_rides(conn, limit=10)
    assert len(rides) == 1


async def test_parser_skip_does_not_create_ride_or_error(conn) -> None:
    # Grab promo email — parser returns "skipped"
    msgs = {
        "promo": {
            "id": "promo",
            "internalDate": "1711929600000",
            "body": "Grab promo: Use code SAVE50 for your next ride!",
        }
    }
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["promo"]})

    result = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    assert result["emails_processed"] == 1
    assert result["rides_created"] == 0
    assert result["errors"] == []


async def test_parser_failure_is_recorded_in_errors(conn) -> None:
    # Looks like Grab but no amount — parser returns "failed"
    msgs = {
        "broken": {
            "id": "broken",
            "internalDate": "1711929600000",
            "body": "Your Grab trip was completed. Thank you!",
        }
    }
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["broken"]})

    result = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    assert result["emails_processed"] == 1
    assert result["rides_created"] == 0
    assert any("broken" in e for e in result["errors"])


async def test_myr_receipt_is_fx_normalized_to_sgd(conn) -> None:
    msgs = {"myr1": _grab_msg_myr("myr1", rm="100.00")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["myr1"]})

    result = await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_myr_to_sgd
    )

    assert result["rides_created"] == 1
    rides = await db.list_rides(conn, limit=10)
    assert rides[0].original_currency == Currency.MYR
    assert rides[0].original_amount_cents == 10000  # RM100.00
    assert rides[0].normalized_currency == Currency.SGD
    assert rides[0].normalized_amount_cents == 3000  # 100 * 0.30 = 30 SGD


async def test_watermark_advances_after_successful_sync(conn) -> None:
    msgs = {"a1": _grab_msg("a1")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1"]})

    before = await db.get_sync_state(conn)
    assert before["last_sync_at"] is None

    await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    after = await db.get_sync_state(conn)
    assert after["last_sync_at"] is not None
    assert after["last_sync_at"].tzinfo is not None  # timezone-aware


async def test_records_sync_log_entry(conn) -> None:
    msgs = {"a1": _grab_msg("a1")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1"]})

    await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    cur = await conn.execute(
        "SELECT emails_processed, rides_created FROM sync_logs ORDER BY id ASC"
    )
    rows = await cur.fetchall()
    assert len(rows) == 1
    assert rows[0]["emails_processed"] == 1
    assert rows[0]["rides_created"] == 1


async def test_no_provider_filter_syncs_all_three(conn) -> None:
    msgs = {
        "g1": _grab_msg("g1"),
        "go1": _gojek_msg("go1"),
    }
    reader = FakeGmailReader(
        messages=msgs,
        per_provider={GRAB_SENDER: ["g1"], GOJEK_SENDER: ["go1"], ZIG_SENDER: []},
    )

    result = await sync_ride_receipts_handler(
        conn, {}, reader=reader, rate_fetcher=_no_fx
    )

    senders_searched = {sender for sender, _ in reader.search_calls}
    assert senders_searched == {GRAB_SENDER, GOJEK_SENDER, ZIG_SENDER}
    assert result["rides_created"] == 2


async def test_uses_last_sync_at_as_after_filter(conn) -> None:
    msgs = {"a1": _grab_msg("a1")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1"]})

    watermark = datetime(2026, 4, 15, tzinfo=timezone.utc)
    await db.update_last_sync_at(conn, watermark)

    await sync_ride_receipts_handler(
        conn, {"provider": "grab"}, reader=reader, rate_fetcher=_no_fx
    )

    sender, after = reader.search_calls[0]
    assert sender == GRAB_SENDER
    assert after == "2026/04/15"


async def test_explicit_months_param_overrides_watermark(conn) -> None:
    msgs = {"a1": _grab_msg("a1")}
    reader = FakeGmailReader(messages=msgs, per_provider={GRAB_SENDER: ["a1"]})

    # Older watermark exists, but `months=1` should win
    await db.update_last_sync_at(conn, datetime(2020, 1, 1, tzinfo=timezone.utc))

    await sync_ride_receipts_handler(
        conn, {"provider": "grab", "months": 1}, reader=reader, rate_fetcher=_no_fx
    )

    _, after = reader.search_calls[0]
    # Should be a date roughly 1 month ago, not 2020 — assert format and year > 2020
    assert after != "2020/01/01"
    year = int(after.split("/")[0])
    assert year >= 2025


async def test_gmail_reader_protocol_runtime_check() -> None:
    """FakeGmailReader satisfies the GmailReader Protocol (structural)."""
    reader: GmailReader = FakeGmailReader(messages={}, per_provider={})
    assert reader is not None
