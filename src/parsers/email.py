"""Provider-specific receipt parsers for Grab, Gojek, and Zig.

Pure functions: input is the raw email body (HTML or plaintext) plus the Gmail
``internalDate`` (Unix epoch in ms, as a string). Output is one of:

- ``{"status": "parsed", "data": {amount_cents, currency, date_ms, pickup, dropoff, confidence}}``
- ``{"status": "skipped", "reason": "..."}``
- ``{"status": "failed"}``

Behavior is a 1:1 port of openclaw's ``src/parsers/emailParser.ts`` so the same
fixtures parse to the same results.
"""

from __future__ import annotations

import re
from typing import Any, TypedDict


class ParsedRide(TypedDict):
    amount_cents: int
    currency: str
    date_ms: int
    pickup: str | None
    dropoff: str | None
    confidence: float


# Result shape — typed as ``dict[str, Any]`` because the keys vary by status.
ParseResult = dict[str, Any]


_STYLE_RE = re.compile(r"<style[^>]*>[\s\S]*?</style>", re.IGNORECASE)
_SCRIPT_RE = re.compile(r"<script[^>]*>[\s\S]*?</script>", re.IGNORECASE)
_BR_RE = re.compile(r"<br\s*/?>", re.IGNORECASE)
_BLOCK_CLOSE_RE = re.compile(r"</(?:p|div|tr|td|th|li|h[1-6])>", re.IGNORECASE)
_TAG_RE = re.compile(r"<[^>]+>")
_NUM_ENTITY_RE = re.compile(r"&#\d+;")
_HSPACE_RE = re.compile(r"[ \t]+")
_BLANK_LINES_RE = re.compile(r"\n\s*\n+")


def _strip_html(html: str) -> str:
    s = _STYLE_RE.sub("", html)
    s = _SCRIPT_RE.sub("", s)
    s = _BR_RE.sub("\n", s)
    s = _BLOCK_CLOSE_RE.sub("\n", s)
    s = _TAG_RE.sub(" ", s)
    s = (
        s.replace("&nbsp;", " ")
        .replace("&NBSP;", " ")
        .replace("&amp;", "&")
        .replace("&AMP;", "&")
        .replace("&lt;", "<")
        .replace("&LT;", "<")
        .replace("&gt;", ">")
        .replace("&GT;", ">")
        .replace("&quot;", '"')
        .replace("&QUOT;", '"')
    )
    s = _NUM_ENTITY_RE.sub("", s)
    s = _HSPACE_RE.sub(" ", s)
    s = _BLANK_LINES_RE.sub("\n", s)
    return s.strip()


def _to_cents(s: str) -> int:
    return round(float(s) * 100)


# --- Grab ----------------------------------------------------------------

_GRAB_SGD_PATTERNS = [
    re.compile(r"total[:\s]*s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"paid[:\s]*s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"fare[:\s]*s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"s\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"sgd\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
]

_GRAB_MYR_PATTERNS = [
    re.compile(r"total[:\s]*rm\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"paid[:\s]*rm\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"fare[:\s]*rm\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"rm\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"myr\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
]

_GENERIC_DOLLAR_RE = re.compile(r"\$(\d+(?:\.\d{2})?)")
_GRAB_TRIP_SECTION_RE = re.compile(r"Your Trip[\s\S]*$", re.IGNORECASE)
_GRAB_LOCATION_PAIR_RE = re.compile(
    r"([^\n]{5,})\n\s*\d{1,2}:\d{2}\s*[AP]M", re.IGNORECASE
)
_GRAB_PICKUP_FALLBACKS = [
    re.compile(r"pick[\s-]*up[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"picked up at[:\s]*([^\n]+)", re.IGNORECASE),
]
_GRAB_DROPOFF_FALLBACKS = [
    re.compile(r"drop[\s-]*off[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"dropped off at[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"destination[:\s]*([^\n]+)", re.IGNORECASE),
]


def parse_grab_receipt(email_body: str, internal_date: str) -> ParseResult:
    cleaned = _strip_html(email_body)
    body = cleaned.lower()

    if "grab" not in body or ("receipt" not in body and "trip" not in body):
        return {"status": "skipped", "reason": "not a Grab receipt"}

    if "grabfood" in body or "grab food" in body:
        return {"status": "skipped", "reason": "GrabFood receipt"}
    if "grabmart" in body or "grab mart" in body:
        return {"status": "skipped", "reason": "GrabMart receipt"}
    if (
        "order summary" in body
        or "delivery fee" in body
        or "your order" in body
    ):
        return {"status": "skipped", "reason": "non-ride receipt (delivery/order)"}

    amount_cents: int | None = None
    currency = "SGD"
    pickup: str | None = None
    dropoff: str | None = None
    confidence = 0.5

    for pat in _GRAB_SGD_PATTERNS:
        m = pat.search(cleaned)
        if m:
            amount_cents = _to_cents(m.group(1))
            currency = "SGD"
            confidence += 0.2
            break

    if amount_cents is None:
        for pat in _GRAB_MYR_PATTERNS:
            m = pat.search(cleaned)
            if m:
                amount_cents = _to_cents(m.group(1))
                currency = "MYR"
                confidence += 0.2
                break

    if amount_cents is None:
        m = _GENERIC_DOLLAR_RE.search(cleaned)
        if m:
            amount_cents = _to_cents(m.group(1))
            confidence += 0.1

    trip = _GRAB_TRIP_SECTION_RE.search(cleaned)
    if trip:
        section = trip.group(0)
        locations: list[str] = []
        for m in _GRAB_LOCATION_PAIR_RE.finditer(section):
            loc = m.group(1).strip()
            if len(loc) > 5:
                locations.append(loc[:200])
        if len(locations) >= 2:
            pickup = locations[0]
            confidence += 0.1
            dropoff = locations[1]
            confidence += 0.1
        elif len(locations) == 1:
            pickup = locations[0]
            confidence += 0.05

    if pickup is None:
        for pat in _GRAB_PICKUP_FALLBACKS:
            m = pat.search(cleaned)
            if m and len(m.group(1).strip()) > 3:
                pickup = m.group(1).strip()[:200]
                confidence += 0.1
                break

    if dropoff is None:
        for pat in _GRAB_DROPOFF_FALLBACKS:
            m = pat.search(cleaned)
            if m and len(m.group(1).strip()) > 3:
                dropoff = m.group(1).strip()[:200]
                confidence += 0.1
                break

    if amount_cents is None:
        return {"status": "failed"}

    return {
        "status": "parsed",
        "data": {
            "amount_cents": amount_cents,
            "currency": currency,
            "date_ms": int(internal_date),
            "pickup": pickup,
            "dropoff": dropoff,
            "confidence": min(confidence, 1.0),
        },
    }


# --- Gojek ---------------------------------------------------------------

_GOJEK_AMOUNT_PATTERNS = [
    re.compile(r"total\s+paid[\s\S]*?s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"total\s+payment[\s\S]*?s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"total[:\s]*s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"fare[:\s]*s?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"s\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"sgd\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"\$(\d+(?:\.\d{2})?)"),
]

_GOJEK_PICKUP_PATTERNS = [
    re.compile(r"Picked up[\s\S]*?from\s*\n\s*([^\n]+)", re.IGNORECASE),
    re.compile(r"pick[\s-]*up[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"from[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"penjemputan[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"titik jemput[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"lokasi awal[:\s]*([^\n]+)", re.IGNORECASE),
]

_GOJEK_DROPOFF_PATTERNS = [
    re.compile(r"Arrived[\s\S]*?at\s*\n\s*([^\n]+)", re.IGNORECASE),
    re.compile(r"drop[\s-]*off[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"tujuan[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"titik antar[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"lokasi akhir[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"destination[:\s]*([^\n]+)", re.IGNORECASE),
    re.compile(r"(?:^|\n)\s*to[:\s]+([^\n]+)", re.IGNORECASE),
]


def parse_gojek_receipt(email_body: str, internal_date: str) -> ParseResult:
    cleaned = _strip_html(email_body)
    body = cleaned.lower()

    if "gojek" not in body and "gocar" not in body and "goride" not in body:
        return {"status": "skipped", "reason": "not a Gojek receipt"}

    if (
        "receipt" not in body
        and "trip" not in body
        and "fare" not in body
        and "perjalanan" not in body
    ):
        return {"status": "skipped", "reason": "not a ride receipt"}

    amount_cents: int | None = None
    pickup: str | None = None
    dropoff: str | None = None
    confidence = 0.5

    for pat in _GOJEK_AMOUNT_PATTERNS:
        m = pat.search(cleaned)
        if m:
            amount_cents = _to_cents(m.group(1))
            confidence += 0.2
            break

    for pat in _GOJEK_PICKUP_PATTERNS:
        m = pat.search(cleaned)
        if m and len(m.group(1).strip()) > 3:
            pickup = m.group(1).strip()[:200]
            confidence += 0.1
            break

    for pat in _GOJEK_DROPOFF_PATTERNS:
        m = pat.search(cleaned)
        if m and len(m.group(1).strip()) > 3:
            dropoff = m.group(1).strip()[:200]
            confidence += 0.1
            break

    if amount_cents is None:
        return {"status": "failed"}

    return {
        "status": "parsed",
        "data": {
            "amount_cents": amount_cents,
            "currency": "SGD",
            "date_ms": int(internal_date),
            "pickup": pickup,
            "dropoff": dropoff,
            "confidence": min(confidence, 1.0),
        },
    }


# --- Zig -----------------------------------------------------------------

_ZIG_AMOUNT_PATTERNS = [
    re.compile(r"You paid[\s\S]*?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"Amount Paid[\s\S]*?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"Balance Due[\s\S]*?\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"s\$\s*(\d+(?:\.\d{2})?)", re.IGNORECASE),
    re.compile(r"\$(\d+(?:\.\d{2})?)"),
]

_ZIG_PICKUP_RE = re.compile(
    r"Pick Up\s*/\s*Drop Off Point\s*@\s*([^\n]+)", re.IGNORECASE
)
_ZIG_TRIP_SECTION_RE = re.compile(r"TRIP DETAILS[\s\S]*$", re.IGNORECASE)
_ZIG_SG_ADDRESS_RE = re.compile(
    r"^[ \t]*(\d+[^,\n]*,\s*Singapore\s+\d{6})$", re.IGNORECASE | re.MULTILINE
)


def parse_zig_receipt(email_body: str, internal_date: str) -> ParseResult:
    cleaned = _strip_html(email_body)
    body = cleaned.lower()

    if "zig" not in body and "cdg" not in body and "comfortdelgro" not in body:
        return {"status": "skipped", "reason": "not a Zig receipt"}

    amount_cents: int | None = None
    pickup: str | None = None
    dropoff: str | None = None
    confidence = 0.5

    for pat in _ZIG_AMOUNT_PATTERNS:
        m = pat.search(cleaned)
        if m:
            amount_cents = _to_cents(m.group(1))
            confidence += 0.2
            break

    pickup_m = _ZIG_PICKUP_RE.search(cleaned)
    if pickup_m and len(pickup_m.group(1).strip()) > 3:
        pickup = pickup_m.group(1).strip()[:200]
        confidence += 0.1

    trip = _ZIG_TRIP_SECTION_RE.search(cleaned)
    if trip:
        section = trip.group(0)
        for m in _ZIG_SG_ADDRESS_RE.finditer(section):
            addr = m.group(1).strip()
            if pickup and addr == pickup:
                continue
            if pickup and addr in pickup:
                continue
            dropoff = addr[:200]
            confidence += 0.1
            break

    if amount_cents is None:
        return {"status": "failed"}

    return {
        "status": "parsed",
        "data": {
            "amount_cents": amount_cents,
            "currency": "SGD",
            "date_ms": int(internal_date),
            "pickup": pickup,
            "dropoff": dropoff,
            "confidence": min(confidence, 1.0),
        },
    }
