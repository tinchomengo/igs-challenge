from dataclasses import replace
from pathlib import Path

from igs.adapters.db import (
    connect,
    customer_id_by_key,
    insert_customer_if_new,
    upsert_booking,
    upsert_review_item,
)
from igs.domain.models import Booking, Customer, EntityType, ReasonCode, ReviewFlag

TABLES = {"customers", "bookings", "payment_events", "messages", "review_items"}

CUSTOMER = Customer(
    dedup_key="email:a@b.com",
    name="Ana",
    email_raw="A@b.com",
    email_norm="a@b.com",
    phone_norm="5491155551201",
)
BOOKING = Booking(
    booking_id="R-1",
    name_raw="Ana",
    trip="Super Bowl LXII",
    trip_date="2028-02-13",
    amount_usd_cents=610000,
    amount_raw="6100",
    source_status="pending_payment",
)


def _db_path(tmp_path: Path) -> Path:
    return tmp_path / "nested" / "app.db"


def test_connect_applies_schema_twice_without_error(tmp_path: Path) -> None:
    connect(_db_path(tmp_path)).close()
    connect(_db_path(tmp_path)).close()

    assert _db_path(tmp_path).exists()


def test_connect_creates_all_tables(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    rows = conn.execute(
        "SELECT name FROM sqlite_master"
        " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    conn.close()

    assert {name for (name,) in rows} == TABLES


def test_connect_creates_no_sqlite_sequence(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE name = 'sqlite_sequence'"
    ).fetchall()
    conn.close()

    assert rows == []


def test_connect_enables_foreign_keys(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    (enabled,) = conn.execute("PRAGMA foreign_keys").fetchone()
    conn.close()

    assert enabled == 1


def test_insert_customer_if_new_inserts_once_and_keeps_first(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))

    first = insert_customer_if_new(conn, CUSTOMER)
    second = insert_customer_if_new(conn, replace(CUSTOMER, name="Other"))
    names = conn.execute("SELECT name FROM customers").fetchall()
    customer_id = customer_id_by_key(conn, CUSTOMER.dedup_key)
    conn.close()

    assert (first, second) == (True, False)
    assert names == [("Ana",)]
    assert customer_id == 1


def test_upsert_booking_starts_status_at_source_status(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))

    upsert_booking(conn, BOOKING, None)
    row = conn.execute("SELECT customer_id, status FROM bookings").fetchone()
    conn.close()

    assert row == (None, "pending_payment")


def test_upsert_booking_updates_source_fields_but_never_status(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    upsert_booking(conn, BOOKING, None)
    conn.execute("UPDATE bookings SET status = 'confirmed'")

    upsert_booking(conn, replace(BOOKING, trip="Wimbledon 2027"), None)
    row = conn.execute("SELECT trip, status FROM bookings").fetchone()
    count = conn.execute("SELECT count(*) FROM bookings").fetchone()
    conn.close()

    assert row == ("Wimbledon 2027", "confirmed")
    assert count == (1,)


def test_upsert_review_item_keeps_one_row_and_refreshes_details(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    flag = ReviewFlag(EntityType.BOOKING, "R-1", ReasonCode.INVALID_AMOUNT, "old")

    upsert_review_item(conn, flag)
    upsert_review_item(conn, replace(flag, details="new"))
    rows = conn.execute(
        "SELECT entity_type, entity_ref, reason_code, details, status FROM review_items"
    ).fetchall()
    conn.close()

    assert rows == [("booking", "R-1", "invalid_amount", "new", "open")]
