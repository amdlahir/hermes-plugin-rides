"""sync_ride_receipts: pull ride receipts from Gmail and log them as rides.

Auth and Gmail API access are delegated to the Hermes ``google-workspace``
skill (`~/.hermes/skills/productivity/google-workspace/scripts/google_api.py`)
so this plugin doesn't need its own OAuth client. The skill must be set up
once via its `setup.py` flow before this tool can be used.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
from collections.abc import Callable
from datetime import date, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any, Protocol

import aiosqlite

from .. import currency as _currency
from .. import db
from ..parsers.email import (
    parse_gojek_receipt,
    parse_grab_receipt,
    parse_zig_receipt,
)
from ..types import Category, Currency, Provider, Ride, RideSource

DEFAULT_CURRENCY = Currency.SGD
DEFAULT_LOOKBACK_MONTHS = 3
SEARCH_PAGE_SIZE = 50

# Provider sender addresses — ported verbatim from openclaw `gmail/api.ts`.
PROVIDER_SENDERS: dict[Provider, str] = {
    Provider.GRAB: "no-reply@grab.com",
    Provider.GOJEK: "no-reply@invoicing.gojek.com",
    Provider.ZIG: "noreply@cdgtaxi.com.sg",
}

# Provider → parser. The parsers are pure and live in src.parsers.email.
_PARSERS: dict[Provider, Callable[[str, str], dict[str, Any]]] = {
    Provider.GRAB: parse_grab_receipt,
    Provider.GOJEK: parse_gojek_receipt,
    Provider.ZIG: parse_zig_receipt,
}


SYNC_RIDE_RECEIPTS_TOOL: dict[str, Any] = {
    "name": "sync_ride_receipts",
    "description": (
        "Pull ride-hailing receipts (Grab, Gojek, Zig) from Gmail via the "
        "google-workspace Hermes skill, parse them, and log each as a ride. "
        "Dedup is automatic via the email message id. Requires the "
        "google-workspace skill to be set up first."
    ),
    "parameters": {
        "type": "object",
        "properties": {
            "provider": {
                "type": "string",
                "enum": [p.value for p in Provider],
                "description": (
                    "Limit sync to one provider. Omit to sync all three."
                ),
            },
            "months": {
                "type": "integer",
                "minimum": 1,
                "maximum": 24,
                "description": (
                    "Look back this many months. If omitted, sync starts from "
                    "the last successful sync watermark; falls back to "
                    f"{DEFAULT_LOOKBACK_MONTHS} months on the first run."
                ),
            },
        },
    },
}


# --- Gmail reader abstraction ------------------------------------------


class GmailReader(Protocol):
    """The minimum Gmail surface the sync tool needs.

    Production uses ``GwsCliGmailReader`` (shells out to ``google_api.py``).
    Tests inject a fake. The protocol is structural — anything matching this
    shape works.
    """

    async def check_auth(self) -> bool: ...

    async def search(
        self, sender: str, after: str | None, max_results: int
    ) -> list[dict[str, Any]]: ...

    async def get(self, msg_id: str) -> dict[str, Any]: ...


def _gws_script_path() -> Path:
    """Path to the google-workspace skill's CLI wrapper."""
    home = Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes")))
    return home / "skills" / "productivity" / "google-workspace" / "scripts" / "google_api.py"


def _hermes_python() -> str:
    """Resolve the Hermes venv Python — prefer HERMES_PYTHON env var."""
    return os.environ.get("HERMES_PYTHON") or sys.executable


def _gws_setup_path() -> Path:
    home = Path(os.environ.get("HERMES_HOME", str(Path.home() / ".hermes")))
    return home / "skills" / "productivity" / "google-workspace" / "scripts" / "setup.py"


class GwsCliGmailReader:
    """GmailReader backed by the google-workspace skill's CLI scripts."""

    async def _run_json(self, script: Path, *args: str) -> Any:
        proc = await asyncio.create_subprocess_exec(
            _hermes_python(),
            str(script),
            *args,
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, stderr = await proc.communicate()
        if proc.returncode != 0:
            raise RuntimeError(
                f"{script.name} {' '.join(args)} failed (rc={proc.returncode}): "
                f"{stderr.decode().strip()}"
            )
        text = stdout.decode().strip()
        if not text:
            return None
        return json.loads(text)

    async def check_auth(self) -> bool:
        proc = await asyncio.create_subprocess_exec(
            _hermes_python(),
            str(_gws_setup_path()),
            "--check",
            stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE,
        )
        stdout, _ = await proc.communicate()
        return "AUTHENTICATED" in stdout.decode()

    async def search(
        self, sender: str, after: str | None, max_results: int
    ) -> list[dict[str, Any]]:
        query = f"from:{sender}"
        if after:
            query += f" after:{after}"
        result = await self._run_json(
            _gws_script_path(), "gmail", "search", query, "--max", str(max_results)
        )
        return result or []

    async def get(self, msg_id: str) -> dict[str, Any]:
        result = await self._run_json(_gws_script_path(), "gmail", "get", msg_id)
        return result or {}


# --- Date helpers ------------------------------------------------------


def _gmail_after_format(when: datetime) -> str:
    """Gmail's ``after:`` operator wants ``YYYY/MM/DD`` (UTC date)."""
    d = when.astimezone(timezone.utc).date()
    return f"{d.year:04d}/{d.month:02d}/{d.day:02d}"


def _ms_to_utc_date(ms_str: str) -> date:
    return datetime.fromtimestamp(int(ms_str) / 1000, tz=timezone.utc).date()


def _parse_gws_date(raw: str | None, fallback: datetime) -> datetime:
    """Parse the ``date`` field returned by the google-workspace CLI.

    The gws CLI returns the email's RFC 2822 ``Date:`` header verbatim
    (e.g. ``"Mon, 27 Apr 2026 14:30:00 +0800"``). Returns the fallback
    if ``raw`` is empty or unparseable so we don't lose a ride entirely
    over a malformed timestamp.
    """
    if not raw:
        return fallback
    try:
        return parsedate_to_datetime(raw)
    except (TypeError, ValueError):
        return fallback


# --- Handler ----------------------------------------------------------


async def sync_ride_receipts_handler(
    conn: aiosqlite.Connection,
    params: dict[str, Any] | None,
    *,
    reader: GmailReader | None = None,
    rate_fetcher: _currency.RateFetcher = _currency.fetch_rate_from_api,
    now: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> dict[str, Any]:
    params = params or {}
    reader = reader or GwsCliGmailReader()

    if not await reader.check_auth():
        return {
            "success": False,
            "emails_processed": 0,
            "rides_created": 0,
            "errors": [
                "Gmail not authenticated. Set up the google-workspace skill first: "
                "`python ~/.hermes/skills/productivity/google-workspace/scripts/setup.py "
                "--check`."
            ],
        }

    # Determine providers in scope
    provider_param = params.get("provider")
    providers: list[Provider] = (
        [Provider(provider_param)] if provider_param else list(PROVIDER_SENDERS)
    )

    # Determine the `after:` watermark
    months = params.get("months")
    if months:
        after_dt: datetime | None = now() - timedelta(days=30 * int(months))
    else:
        state = await db.get_sync_state(conn)
        after_dt = state["last_sync_at"]
        if after_dt is None:
            after_dt = now() - timedelta(days=30 * DEFAULT_LOOKBACK_MONTHS)
    after_str = _gmail_after_format(after_dt) if after_dt else None

    errors: list[str] = []
    total_processed = 0
    total_created = 0

    for prov in providers:
        sender = PROVIDER_SENDERS[prov]
        try:
            messages = await reader.search(sender, after_str, SEARCH_PAGE_SIZE)
        except Exception as err:  # noqa: BLE001
            errors.append(f"search failed for {prov.value}: {err}")
            continue

        parser = _PARSERS[prov]
        for msg in messages:
            msg_id = msg.get("id")
            if not msg_id:
                continue
            try:
                detail = await reader.get(msg_id)
            except Exception as err:  # noqa: BLE001
                errors.append(f"fetch failed for {msg_id}: {err}")
                continue

            total_processed += 1
            body = detail.get("body") or ""
            # The gws CLI returns the email's RFC 2822 ``Date:`` header as
            # ``date``. Fall back to "now" rather than 1970-01-01 if the
            # header is missing or unparseable.
            email_dt = _parse_gws_date(detail.get("date"), now())
            internal_date_ms = str(int(email_dt.timestamp() * 1000))
            if not body:
                errors.append(f"empty body for message {msg_id}")
                continue

            result = parser(body, internal_date_ms)
            if result["status"] == "skipped":
                continue
            if result["status"] == "failed":
                errors.append(f"failed to parse {prov.value} receipt {msg_id}")
                continue

            data = result["data"]
            original_currency = Currency(data["currency"])
            normalized_cents = await _currency.convert_amount_cents(
                conn,
                data["amount_cents"],
                original_currency,
                DEFAULT_CURRENCY,
                fetcher=rate_fetcher,
            )
            ride = Ride(
                provider=prov,
                original_amount_cents=data["amount_cents"],
                original_currency=original_currency,
                normalized_amount_cents=normalized_cents,
                normalized_currency=DEFAULT_CURRENCY,
                date=email_dt.astimezone(timezone.utc).date(),
                pickup=data["pickup"],
                dropoff=data["dropoff"],
                category=Category.PERSONAL,
                source=RideSource.EMAIL,
                raw_email_id=msg_id,
                confidence=data["confidence"],
            )
            inserted_id = await db.add_ride_if_new(conn, ride)
            if inserted_id is not None:
                total_created += 1

    when = now()
    await db.update_last_sync_at(conn, when)
    await db.record_sync_log(
        conn,
        timestamp=when,
        emails_processed=total_processed,
        rides_created=total_created,
        errors=errors or None,
    )

    return {
        "success": True,
        "emails_processed": total_processed,
        "rides_created": total_created,
        "errors": errors,
    }
