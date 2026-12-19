import sqlite3
from dataclasses import replace
from pathlib import Path

import pytest

from igs.adapters.db import (
    auto_close_review_items,
    connect,
    count_classified_messages,
    count_rows,
    customer_id_by_key,
    insert_customer_if_new,
    insert_message_if_new,
    insert_payment_event_if_new,
    list_open_review_items,
    list_unclassified_messages,
    load_booking_context,
    load_bookings,
    load_payment_events,
    payment_event_raw_json,
    save_classification,
    update_booking_status,
    update_payment_event_outcome,
    upsert_booking,
    upsert_review_item,
)
from igs.domain.models import (
    Booking,
    BookingContext,
    Category,
    Classification,
    Customer,
    EntityType,
    EventOutcome,
    MessageRow,
    Outcome,
    PaymentEvent,
    ReasonCode,
    ReviewFlag,
)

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
EVENT = PaymentEvent(
    event_id="evt_1",
    booking_id="R-1",
    amount_usd_cents=610000,
    provider_status="approved",
    occurred_at="2026-12-10T14:02:11Z",
    raw_json='{"a": 1}',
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


def test_insert_payment_event_if_new_stores_once_and_keeps_first(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))

    first = insert_payment_event_if_new(conn, EVENT)
    second = insert_payment_event_if_new(conn, replace(EVENT, raw_json='{"b": 2}'))
    stored = load_payment_events(conn)
    raw_json = payment_event_raw_json(conn, "evt_1")
    conn.close()

    assert (first, second) == (True, False)
    assert stored == [EVENT]
    assert raw_json == '{"a": 1}'


def test_load_bookings_round_trips_and_updates_write_in_place(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    upsert_booking(conn, BOOKING, None)
    insert_payment_event_if_new(conn, EVENT)

    update_booking_status(conn, "R-1", "confirmed")
    update_payment_event_outcome(conn, "evt_1", Outcome.APPLIED)
    bookings = load_bookings(conn)
    status = conn.execute("SELECT status FROM bookings").fetchone()
    outcome = conn.execute("SELECT outcome FROM payment_events").fetchone()
    conn.close()

    assert bookings == [BOOKING]
    assert (status, outcome) == (("confirmed",), ("applied",))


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


def _statuses(conn: sqlite3.Connection) -> dict[str, str]:
    """Review item status keyed by entity_ref."""
    return dict(conn.execute("SELECT entity_ref, status FROM review_items"))


def test_upsert_review_item_reopens_auto_closed_and_keeps_resolved(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    auto = ReviewFlag(EntityType.BOOKING, "R-1", ReasonCode.INVALID_AMOUNT, "old")
    resolved = ReviewFlag(EntityType.BOOKING, "R-2", ReasonCode.INVALID_AMOUNT, "old")
    still_open = ReviewFlag(EntityType.BOOKING, "R-3", ReasonCode.INVALID_AMOUNT, "o")
    for flag in (auto, resolved, still_open):
        upsert_review_item(conn, flag)
    conn.execute(
        "UPDATE review_items SET status = 'auto_closed' WHERE entity_ref = 'R-1'"
    )
    conn.execute("UPDATE review_items SET status = 'resolved' WHERE entity_ref = 'R-2'")

    for flag in (auto, resolved, still_open):
        upsert_review_item(conn, replace(flag, details="new"))
    statuses = _statuses(conn)
    details = {d for (d,) in conn.execute("SELECT details FROM review_items")}
    conn.close()

    assert statuses == {"R-1": "open", "R-2": "resolved", "R-3": "open"}
    assert details == {"new"}


def test_auto_close_review_items_closes_only_open_unraised_items_of_given_codes(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    raised = ReviewFlag(EntityType.BOOKING, "R-1", ReasonCode.INVALID_AMOUNT, "a")
    stale = ReviewFlag(EntityType.BOOKING, "R-2", ReasonCode.INVALID_AMOUNT, "a")
    other_code = ReviewFlag(EntityType.BOOKING, "R-3", ReasonCode.INVALID_EMAIL, "e")
    resolved = ReviewFlag(EntityType.BOOKING, "R-4", ReasonCode.INVALID_AMOUNT, "a")
    closed = ReviewFlag(EntityType.BOOKING, "R-5", ReasonCode.INVALID_AMOUNT, "a")
    for flag in (raised, stale, other_code, resolved, closed):
        upsert_review_item(conn, flag)
    conn.execute("UPDATE review_items SET status = 'resolved' WHERE entity_ref = 'R-4'")
    conn.execute(
        "UPDATE review_items SET status = 'auto_closed' WHERE entity_ref = 'R-5'"
    )

    count = auto_close_review_items(
        conn, frozenset({ReasonCode.INVALID_AMOUNT}), [raised]
    )
    again = auto_close_review_items(
        conn, frozenset({ReasonCode.INVALID_AMOUNT}), [raised]
    )
    statuses = _statuses(conn)
    conn.close()

    assert (count, again) == (1, 0)
    assert statuses == {
        "R-1": "open",
        "R-2": "auto_closed",
        "R-3": "open",
        "R-4": "resolved",
        "R-5": "auto_closed",
    }


def test_connect_accepts_auto_closed_status_and_rejects_unknown(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    upsert_review_item(
        conn, ReviewFlag(EntityType.BOOKING, "R-1", ReasonCode.INVALID_AMOUNT, "a")
    )

    conn.execute("UPDATE review_items SET status = 'auto_closed'")
    with pytest.raises(sqlite3.IntegrityError):
        conn.execute("UPDATE review_items SET status = 'closed'")
    conn.close()


def test_list_open_review_items_skips_resolved_and_orders_by_code_then_ref(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    partial = ReviewFlag(EntityType.BOOKING, "R-2", ReasonCode.PARTIAL_PAYMENT, "p")
    amount_r3 = ReviewFlag(EntityType.BOOKING, "R-3", ReasonCode.INVALID_AMOUNT, "a3")
    amount_r1 = ReviewFlag(EntityType.BOOKING, "R-1", ReasonCode.INVALID_AMOUNT, "a1")
    resolved = ReviewFlag(EntityType.BOOKING, "R-4", ReasonCode.INVALID_EMAIL, "e")
    closed = ReviewFlag(EntityType.BOOKING, "R-5", ReasonCode.INVALID_EMAIL, "e")
    for flag in (partial, amount_r3, amount_r1, resolved, closed):
        upsert_review_item(conn, flag)
    conn.execute("UPDATE review_items SET status = 'resolved' WHERE entity_ref = 'R-4'")
    conn.execute(
        "UPDATE review_items SET status = 'auto_closed' WHERE entity_ref = 'R-5'"
    )

    items = list_open_review_items(conn)
    conn.close()

    assert items == [amount_r1, amount_r3, partial]


def test_count_rows_counts_every_table(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    empty = count_rows(conn)
    upsert_booking(conn, BOOKING, None)
    insert_payment_event_if_new(conn, EVENT)
    insert_payment_event_if_new(conn, replace(EVENT, event_id="evt_2"))

    counts = count_rows(conn)
    conn.close()

    assert list(empty) == [
        "customers",
        "bookings",
        "payment_events",
        "messages",
        "review_items",
    ]
    assert set(empty.values()) == {0}
    assert counts == {
        "customers": 0,
        "bookings": 1,
        "payment_events": 2,
        "messages": 0,
        "review_items": 0,
    }


MESSAGE = MessageRow(message_id="M-1", booking_id="R-1", text="Quiero cancelar.")
CLASSIFICATION = Classification(
    category=Category.PAYMENT_ISSUE,
    intents=(Category.PAYMENT_ISSUE, Category.BOOKING_CHANGE),
    confidence=0.9,
    reason="Asks about a payment.",
)


def test_insert_message_if_new_stores_once(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))

    first = insert_message_if_new(conn, MESSAGE)
    second = insert_message_if_new(conn, replace(MESSAGE, text="other"))
    unclassified = list_unclassified_messages(conn)
    conn.close()

    assert (first, second) == (True, False)
    assert unclassified == [MESSAGE]


def test_save_classification_writes_once_and_never_overwrites(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    insert_message_if_new(conn, MESSAGE)
    insert_message_if_new(conn, replace(MESSAGE, message_id="M-2"))

    save_classification(conn, "M-1", CLASSIFICATION, "keyword")
    save_classification(
        conn, "M-1", replace(CLASSIFICATION, category=Category.OTHER), "other"
    )
    row = conn.execute(
        "SELECT category, intents, confidence, reason, classifier"
        " FROM messages WHERE message_id = 'M-1'"
    ).fetchone()
    unclassified = list_unclassified_messages(conn)
    classified = count_classified_messages(conn)
    conn.close()

    assert row == (
        "payment_issue",
        '["payment_issue", "booking_change"]',
        0.9,
        "Asks about a payment.",
        "keyword",
    )
    assert [message.message_id for message in unclassified] == ["M-2"]
    assert classified == 1


def test_load_booking_context_reads_booking_and_event_outcomes(
    tmp_path: Path,
) -> None:
    conn = connect(_db_path(tmp_path))
    upsert_booking(conn, BOOKING, None)
    insert_payment_event_if_new(conn, EVENT)
    insert_payment_event_if_new(conn, replace(EVENT, event_id="evt_0"))
    update_payment_event_outcome(conn, "evt_1", Outcome.APPLIED)

    context = load_booking_context(conn, "R-1")
    missing = load_booking_context(conn, "R-404")
    conn.close()

    assert context == BookingContext(
        booking_id="R-1",
        source_status="pending_payment",
        status="pending_payment",
        amount_usd_cents=610000,
        events=(
            EventOutcome("evt_0", 610000, None),
            EventOutcome("evt_1", 610000, "applied"),
        ),
    )
    assert missing is None
