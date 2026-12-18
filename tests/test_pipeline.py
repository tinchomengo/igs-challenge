"""Acceptance and idempotency on the real input files (spec §9, §10)."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from igs.adapters.db import connect
from igs.pipeline import (
    CustomersAndBookingsCounters,
    PaymentsCounters,
    run_customers_and_bookings,
    run_payments,
)

INPUT_DIR = Path(__file__).resolve().parents[1] / "data/input"
BOOKINGS_PATH = INPUT_DIR / "reservas.csv"
PAYMENTS_PATH = INPUT_DIR / "avisos_de_pago.json"


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "app.db")
    yield connection
    connection.close()


def _run_all(
    conn: sqlite3.Connection,
) -> tuple[CustomersAndBookingsCounters, PaymentsCounters]:
    return (
        run_customers_and_bookings(conn, BOOKINGS_PATH),
        run_payments(conn, PAYMENTS_PATH),
    )


def _scalar(conn: sqlite3.Connection, sql: str, *params: str) -> object:
    return conn.execute(sql, params).fetchone()[0]


def _customer_id(conn: sqlite3.Connection, booking_id: str) -> object:
    return _scalar(
        conn, "SELECT customer_id FROM bookings WHERE booking_id = ?", booking_id
    )


def test_customers_and_bookings_counters(conn: sqlite3.Connection) -> None:
    counters = run_customers_and_bookings(conn, BOOKINGS_PATH)

    assert counters == CustomersAndBookingsCounters(
        customers_inserted=19,
        customers_existing=0,
        bookings_upserted=22,
        duplicate_rows=1,
        flagged=4,
    )


def test_payments_counters(conn: sqlite3.Connection) -> None:
    _, counters = _run_all(conn)

    assert counters == PaymentsCounters(
        events_new=10,
        events_already_stored=1,
        applied=5,
        overpayment=1,
        orphan=1,
        on_cancelled=1,
        rejected=1,
        pending=1,
        unverifiable=0,
        flagged=4,
    )


def test_fr1_loads_customers_without_duplicates(conn: sqlite3.Connection) -> None:
    run_customers_and_bookings(conn, BOOKINGS_PATH)

    assert _scalar(conn, "SELECT count(*) FROM customers") == 19
    for first, second in [
        ("R-1001", "R-1005"),
        ("R-1002", "R-1013"),
        ("R-1004", "R-1021"),
    ]:
        assert _customer_id(conn, first) is not None
        assert _customer_id(conn, first) == _customer_id(conn, second)


def test_fr2_loads_bookings_normalized(conn: sqlite3.Connection) -> None:
    run_customers_and_bookings(conn, BOOKINGS_PATH)

    assert _scalar(conn, "SELECT count(*) FROM bookings") == 22
    assert (
        _scalar(conn, "SELECT count(*) FROM bookings WHERE booking_id = 'R-1007'") == 1
    )
    assert (
        _scalar(conn, "SELECT trip_date FROM bookings WHERE booking_id = 'R-1009'")
        == "2027-05-23"
    )
    null_amounts = conn.execute(
        "SELECT booking_id FROM bookings WHERE amount_usd_cents IS NULL"
        " ORDER BY booking_id"
    ).fetchall()
    assert null_amounts == [("R-1008",), ("R-1016",)]
    assert (
        _scalar(conn, "SELECT count(*) FROM bookings WHERE status != source_status")
        == 0
    )


@pytest.mark.parametrize(
    ("booking_id", "status"),
    [
        ("R-1003", "confirmed"),
        ("R-1005", "confirmed"),
        ("R-1013", "confirmed"),
        ("R-1020", "confirmed"),
        ("R-1018", "partially_paid"),
        ("R-1010", "cancelled"),
        ("R-1006", "pending_payment"),
        ("R-1021", "pending_payment"),
    ],
)
def test_fr3_updates_booking_status_from_payments(
    conn: sqlite3.Connection, booking_id: str, status: str
) -> None:
    _run_all(conn)

    assert (
        _scalar(conn, "SELECT status FROM bookings WHERE booking_id = ?", booking_id)
        == status
    )


def test_fr4_never_registers_a_payment_twice(conn: sqlite3.Connection) -> None:
    _run_all(conn)

    assert _scalar(conn, "SELECT count(*) FROM payment_events") == 10
    assert (
        _scalar(conn, "SELECT count(*) FROM payment_events WHERE event_id = 'evt_002'")
        == 1
    )
    assert (
        _scalar(conn, "SELECT outcome FROM payment_events WHERE event_id = 'evt_008'")
        == "overpayment"
    )
    totals = conn.execute(
        "SELECT outcome, count(*) FROM payment_events GROUP BY outcome"
    ).fetchall()
    assert dict(totals) == {
        "applied": 5,
        "overpayment": 1,
        "orphan": 1,
        "on_cancelled": 1,
        "rejected": 1,
        "pending": 1,
    }


def test_fr5_flags_exactly_the_non_message_review_items(
    conn: sqlite3.Connection,
) -> None:
    _run_all(conn)

    items = conn.execute(
        "SELECT entity_type, entity_ref, reason_code FROM review_items"
    ).fetchall()
    assert sorted(items) == [
        ("booking", "R-1006", "invalid_email"),
        ("booking", "R-1008", "invalid_amount"),
        ("booking", "R-1014", "invalid_email"),
        ("booking", "R-1016", "invalid_amount"),
        ("booking", "R-1018", "partial_payment"),
        ("payment_event", "evt_006", "orphan_payment"),
        ("payment_event", "evt_008", "suspected_double_charge"),
        ("payment_event", "evt_009", "payment_on_cancelled_booking"),
    ]


def test_customers_and_bookings_rerun_changes_nothing(
    conn: sqlite3.Connection,
) -> None:
    run_customers_and_bookings(conn, BOOKINGS_PATH)
    first_dump = list(conn.iterdump())

    second = run_customers_and_bookings(conn, BOOKINGS_PATH)

    assert list(conn.iterdump()) == first_dump
    assert second.customers_inserted == 0
    assert second.customers_existing == 19


def test_pipeline_rerun_changes_nothing(conn: sqlite3.Connection) -> None:
    _, first = _run_all(conn)
    first_dump = list(conn.iterdump())

    _, second = _run_all(conn)

    assert list(conn.iterdump()) == first_dump
    assert second.events_new == 0
    assert second.events_already_stored == 11
    assert (second.applied, second.overpayment) == (first.applied, first.overpayment)
