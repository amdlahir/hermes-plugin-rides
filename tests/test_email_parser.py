"""Regression tests for receipt parsers, mirrored from openclaw's emailParser.test.ts."""

from __future__ import annotations

import math

from src.parsers.email import parse_gojek_receipt, parse_grab_receipt, parse_zig_receipt

# --- Grab ----------------------------------------------------------------

GRAB_INTERNAL_DATE = "1711929600000"  # 2024-04-01


def test_grab_extracts_amount_and_locations_from_sgd_receipt() -> None:
    body = (
        "Grab E-Receipt\nTotal Paid\nSGD 15.50\nYour Trip\n"
        "2.5 km \n143 Pasir Ris Grove\n9:34PM\nBugis Junction\n9:50PM\nGrab Singapore"
    )
    result = parse_grab_receipt(body, GRAB_INTERNAL_DATE)

    assert result["status"] == "parsed"
    data = result["data"]
    assert data["amount_cents"] == 1550
    assert data["currency"] == "SGD"
    assert data["pickup"] == "143 Pasir Ris Grove"
    assert data["dropoff"] == "Bugis Junction"


def test_grab_extracts_amount_from_myr_receipt() -> None:
    body = (
        "Grab E-Receipt\nTotal Paid\nRM12.50\nYour Trip\n"
        "5.0 km\nKLCC Tower\n2:00PM\nBukit Bintang Plaza\n2:20PM"
    )
    result = parse_grab_receipt(body, GRAB_INTERNAL_DATE)

    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 1250
    assert result["data"]["currency"] == "MYR"
    assert result["data"]["pickup"] == "KLCC Tower"
    assert result["data"]["dropoff"] == "Bukit Bintang Plaza"


def test_grab_extracts_amount_with_sgd_prefix() -> None:
    result = parse_grab_receipt("Grab receipt\nFare: SGD 8.00", GRAB_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 800
    assert result["data"]["currency"] == "SGD"


def test_grab_skips_non_grab_email() -> None:
    result = parse_grab_receipt("Your Gojek trip receipt\nTotal: S$15.50", GRAB_INTERNAL_DATE)
    assert result["status"] == "skipped"


def test_grab_fails_when_no_amount() -> None:
    result = parse_grab_receipt("Your Grab trip was completed. Thank you!", GRAB_INTERNAL_DATE)
    assert result["status"] == "failed"


def test_grab_skips_promo_email() -> None:
    result = parse_grab_receipt(
        "Grab promo: Use code SAVE50 for your next ride!", GRAB_INTERNAL_DATE
    )
    assert result["status"] == "skipped"


def test_grab_skips_grabfood_receipt() -> None:
    body = (
        "Grab E-Receipt\nGrabFood\nOrder Summary\n"
        "Total: S$25.00\nDelivery Fee: S$3.00"
    )
    result = parse_grab_receipt(body, GRAB_INTERNAL_DATE)
    assert result["status"] == "skipped"
    assert result["reason"] == "GrabFood receipt"


def test_grab_skips_grabmart_receipt() -> None:
    body = "Grab E-Receipt\nGrabMart\nYour Order\nTotal: S$15.00"
    result = parse_grab_receipt(body, GRAB_INTERNAL_DATE)
    assert result["status"] == "skipped"
    assert result["reason"] == "GrabMart receipt"


def test_grab_uses_internal_date_as_ride_date() -> None:
    result = parse_grab_receipt("Your Grab trip receipt\nTotal: S$10.00", GRAB_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["date_ms"] == 1711929600000


def test_grab_confidence_with_full_extraction() -> None:
    full = (
        "Grab receipt\nTotal: S$10.00\nYour Trip\n"
        "2.5 km\nOrchard Road\n9:00PM\nBugis Street\n9:15PM"
    )
    result = parse_grab_receipt(full, GRAB_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert math.isclose(result["data"]["confidence"], 0.9, abs_tol=1e-6)


def test_grab_confidence_with_amount_only() -> None:
    result = parse_grab_receipt("Grab receipt\nTotal: S$10.00", GRAB_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["confidence"] == 0.7


# --- Gojek ---------------------------------------------------------------

GOJEK_INTERNAL_DATE = "1711929600000"


def test_gojek_extracts_amount_from_sgd_receipt() -> None:
    body = (
        "Gojek trip receipt\nFare: S$8.50\n"
        "From: Marina Bay Sands\nDestination: Bugis Junction"
    )
    result = parse_gojek_receipt(body, GOJEK_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 850
    assert result["data"]["currency"] == "SGD"
    assert result["data"]["pickup"] == "Marina Bay Sands"
    assert result["data"]["dropoff"] == "Bugis Junction"


def test_gojek_recognizes_goride_receipt() -> None:
    result = parse_gojek_receipt("GoRide trip fare receipt\nTotal: $12.00", GOJEK_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 1200


def test_gojek_recognizes_gocar_receipt() -> None:
    result = parse_gojek_receipt("GoCar trip receipt\nTotal: S$20.00", GOJEK_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 2000


def test_gojek_skips_non_gojek_email() -> None:
    result = parse_gojek_receipt("Your Grab trip receipt\nTotal: S$15.50", GOJEK_INTERNAL_DATE)
    assert result["status"] == "skipped"


def test_gojek_fails_when_no_amount() -> None:
    result = parse_gojek_receipt(
        "Your Gojek trip was completed. Thank you!", GOJEK_INTERNAL_DATE
    )
    assert result["status"] == "failed"


def test_gojek_extracts_indonesian_pickup_dropoff() -> None:
    body = (
        "Gojek trip receipt\nTotal: S$10.00\n"
        "Penjemputan: Jalan Sudirman\nTujuan: Grand Indonesia"
    )
    result = parse_gojek_receipt(body, GOJEK_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["pickup"] == "Jalan Sudirman"
    assert result["data"]["dropoff"] == "Grand Indonesia"


# --- Zig -----------------------------------------------------------------

ZIG_INTERNAL_DATE = "1743328800000"  # 2025-03-30


def test_zig_extracts_amount_pickup_dropoff_from_cdg_receipt() -> None:
    body = "\n".join(
        [
            "Zig by comfortdelgro",
            "Hey Mr AMIN!",
            "Thank you for booking CDG Zig",
            "Trip ID : 5659485096",
            "$11.60",
            "Amount Paid",
            "PAYMENT DETAILS",
            "Fare",
            "$9.80",
            "Total Fare",
            "$9.80",
            "Platform Fee",
            "$1.30",
            "Driver Fee",
            "$0.50",
            "Balance Due",
            "$11.60",
            "You paid",
            "$11.60",
            "TRIP DETAILS",
            "30 Mar 2026, 14:00",
            "Pick Up / Drop Off Point @ Century Square, 2 Tampines Central 5, Singapore 529509",
            "647 Pasir Ris Drive 10, Singapore 510647",
            "You rode with",
            "NG AH HOCK",
            "SH7460S",
            "Comfort",
            "Trip No.",
            "5659485096",
            "Start Trip",
            "30 Mar 2026, 13:43",
            "End Trip",
            "30 Mar 2026, 14:00",
            "Distance Run",
            "6.80km",
        ]
    )
    result = parse_zig_receipt(body, ZIG_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 1160
    assert result["data"]["currency"] == "SGD"
    assert (
        result["data"]["pickup"]
        == "Century Square, 2 Tampines Central 5, Singapore 529509"
    )
    assert result["data"]["dropoff"] == "647 Pasir Ris Drive 10, Singapore 510647"


def test_zig_extracts_amount_with_s_prefix() -> None:
    result = parse_zig_receipt(
        "CDG Zig\nYou paid\nS$15.00\nAmount Paid", ZIG_INTERNAL_DATE
    )
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 1500
    assert result["data"]["currency"] == "SGD"


def test_zig_skips_non_zig_email() -> None:
    result = parse_zig_receipt("Your Grab trip receipt\nTotal: S$15.50", ZIG_INTERNAL_DATE)
    assert result["status"] == "skipped"


def test_zig_fails_when_no_amount() -> None:
    result = parse_zig_receipt(
        "CDG Zig ride completed. Thank you for riding!", ZIG_INTERNAL_DATE
    )
    assert result["status"] == "failed"


def test_zig_uses_internal_date_as_ride_date() -> None:
    result = parse_zig_receipt(
        "CDG Zig\nYou paid\n$10.00\nAmount Paid", ZIG_INTERNAL_DATE
    )
    assert result["status"] == "parsed"
    assert result["data"]["date_ms"] == 1743328800000


def test_zig_confidence_with_full_extraction() -> None:
    full = "\n".join(
        [
            "CDG Zig",
            "You paid",
            "$10.00",
            "Amount Paid",
            "TRIP DETAILS",
            "Pick Up / Drop Off Point @ Orchard Road, Singapore 238867",
            "647 Pasir Ris Drive 10, Singapore 510647",
        ]
    )
    result = parse_zig_receipt(full, ZIG_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert math.isclose(result["data"]["confidence"], 0.9, abs_tol=1e-6)


def test_zig_confidence_with_amount_only() -> None:
    result = parse_zig_receipt(
        "CDG Zig\nYou paid\n$10.00\nAmount Paid", ZIG_INTERNAL_DATE
    )
    assert result["status"] == "parsed"
    assert result["data"]["confidence"] == 0.7


# --- HTML stripping ------------------------------------------------------


def test_strips_html_tags_and_entities() -> None:
    """HTML emails come through Gmail; parser must strip tags and decode entities."""
    body = (
        "<html><body><style>.x{}</style>"
        "<p>Grab E-Receipt</p><p>Total Paid&nbsp;&nbsp;<b>S$15.50</b></p>"
        "<p>Your Trip</p><p>Orchard Road</p><p>9:00PM</p>"
        "<p>Bugis Street</p><p>9:15PM</p>"
        "</body></html>"
    )
    result = parse_grab_receipt(body, GRAB_INTERNAL_DATE)
    assert result["status"] == "parsed"
    assert result["data"]["amount_cents"] == 1550
