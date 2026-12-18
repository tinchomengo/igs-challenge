"""Acceptance and idempotency on the real input files (spec §9, §10)."""

import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from igs.adapters.db import connect
from igs.pipeline import CustomersAndBookingsCounters, run_customers_and_bookings

BOOKINGS_PATH = Path(__file__).resolve().parents[1] / "data/input/reservas.csv"


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "app.db")
    yield connection
    connection.close()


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


def test_fr5_flags_exactly_the_booking_review_items(conn: sqlite3.Connection) -> None:
    run_customers_and_bookings(conn, BOOKINGS_PATH)

    items = conn.execute(
        "SELECT entity_type, entity_ref, reason_code FROM review_items"
    ).fetchall()
    assert sorted(items) == [
        ("booking", "R-1006", "invalid_email"),
        ("booking", "R-1008", "invalid_amount"),
        ("booking", "R-1014", "invalid_email"),
        ("booking", "R-1016", "invalid_amount"),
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
