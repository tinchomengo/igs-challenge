"""SQLite access. All SQL lives in this module."""

import json
import sqlite3
from collections.abc import Iterable
from importlib.resources import files
from pathlib import Path

from igs.domain.models import (
    Booking,
    BookingContext,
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

TABLES = ("customers", "bookings", "payment_events", "messages", "review_items")
"""Every table, in pipeline order; the run summary counts their rows."""


def connect(path: str | Path) -> sqlite3.Connection:
    """Open the database at `path`, creating parent folders and applying the schema."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    schema = files("igs.adapters").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    return conn


def insert_customer_if_new(conn: sqlite3.Connection, customer: Customer) -> bool:
    """Insert the customer unless its dedup key exists; return whether it inserted.

    First seen wins: an existing customer is never updated, so re-runs can't flip it.
    """
    cursor = conn.execute(
        """
        INSERT INTO customers (dedup_key, name, email_raw, email_norm, phone_norm)
        VALUES (?, ?, ?, ?, ?)
        ON CONFLICT (dedup_key) DO NOTHING
        """,
        (
            customer.dedup_key,
            customer.name,
            customer.email_raw,
            customer.email_norm,
            customer.phone_norm,
        ),
    )
    return cursor.rowcount == 1


def customer_id_by_key(conn: sqlite3.Connection, dedup_key: str) -> int:
    """Return the id of the customer with this dedup key."""
    row = conn.execute(
        "SELECT id FROM customers WHERE dedup_key = ?", (dedup_key,)
    ).fetchone()
    if row is None:
        raise LookupError(f"no customer with key {dedup_key!r}")
    customer_id: int = row[0]
    return customer_id


def upsert_booking(
    conn: sqlite3.Connection, booking: Booking, customer_id: int | None
) -> None:
    """Insert or update a booking from the sheet.

    On insert `status` starts as `source_status`. On update only the source fields
    change: `status` is written afterwards only by the payments stage.
    """
    conn.execute(
        """
        INSERT INTO bookings (
            booking_id, customer_id, name_raw, trip, trip_date,
            amount_usd_cents, amount_raw, source_status, status
        )
        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
        ON CONFLICT (booking_id) DO UPDATE SET
            customer_id = excluded.customer_id,
            name_raw = excluded.name_raw,
            trip = excluded.trip,
            trip_date = excluded.trip_date,
            amount_usd_cents = excluded.amount_usd_cents,
            amount_raw = excluded.amount_raw,
            source_status = excluded.source_status
        """,
        (
            booking.booking_id,
            customer_id,
            booking.name_raw,
            booking.trip,
            booking.trip_date,
            booking.amount_usd_cents,
            booking.amount_raw,
            booking.source_status,
            booking.source_status,
        ),
    )


def load_bookings(conn: sqlite3.Connection) -> list[Booking]:
    """Return every stored booking, ordered by booking_id."""
    rows = conn.execute(
        """
        SELECT booking_id, name_raw, trip, trip_date,
               amount_usd_cents, amount_raw, source_status
        FROM bookings
        ORDER BY booking_id
        """
    ).fetchall()
    return [Booking(*row) for row in rows]


def insert_payment_event_if_new(conn: sqlite3.Connection, event: PaymentEvent) -> bool:
    """Store the event unless its event_id exists; return whether it inserted.

    This primary key is what keeps a payment from ever being registered twice.
    """
    cursor = conn.execute(
        """
        INSERT INTO payment_events (
            event_id, booking_id, amount_usd_cents,
            provider_status, occurred_at, raw_json
        )
        VALUES (?, ?, ?, ?, ?, ?)
        ON CONFLICT (event_id) DO NOTHING
        """,
        (
            event.event_id,
            event.booking_id,
            event.amount_usd_cents,
            event.provider_status,
            event.occurred_at,
            event.raw_json,
        ),
    )
    return cursor.rowcount == 1


def payment_event_raw_json(conn: sqlite3.Connection, event_id: str) -> str:
    """Return the payload stored for this event_id."""
    row = conn.execute(
        "SELECT raw_json FROM payment_events WHERE event_id = ?", (event_id,)
    ).fetchone()
    if row is None:
        raise LookupError(f"no payment event {event_id!r}")
    raw_json: str = row[0]
    return raw_json


def load_payment_events(conn: sqlite3.Connection) -> list[PaymentEvent]:
    """Return every stored payment event, ordered by event_id."""
    rows = conn.execute(
        """
        SELECT event_id, booking_id, amount_usd_cents, provider_status,
               occurred_at, raw_json
        FROM payment_events
        ORDER BY event_id
        """
    ).fetchall()
    return [PaymentEvent(*row) for row in rows]


def update_payment_event_outcome(
    conn: sqlite3.Connection, event_id: str, outcome: Outcome
) -> None:
    """Write the outcome reconciliation derived for this event."""
    conn.execute(
        "UPDATE payment_events SET outcome = ? WHERE event_id = ?",
        (outcome, event_id),
    )


def update_booking_status(
    conn: sqlite3.Connection, booking_id: str, status: str
) -> None:
    """Write the status reconciliation derived for this booking."""
    conn.execute(
        "UPDATE bookings SET status = ? WHERE booking_id = ?", (status, booking_id)
    )


def upsert_review_item(conn: sqlite3.Connection, flag: ReviewFlag) -> None:
    """Insert one review item per problem; on repeat refresh its details.

    A raised item that was auto-closed reopens. A resolved item stays resolved:
    the program never overrides a person's decision.
    """
    conn.execute(
        """
        INSERT INTO review_items (entity_type, entity_ref, reason_code, details)
        VALUES (?, ?, ?, ?)
        ON CONFLICT (entity_type, entity_ref, reason_code) DO UPDATE SET
            details = excluded.details,
            status = CASE
                WHEN review_items.status = 'auto_closed' THEN 'open'
                ELSE review_items.status
            END
        """,
        (flag.entity_type, flag.entity_ref, flag.reason_code, flag.details),
    )


def auto_close_review_items(
    conn: sqlite3.Connection,
    reason_codes: frozenset[ReasonCode],
    raised: Iterable[ReviewFlag],
) -> int:
    """Auto-close open items with these codes that weren't raised; return how many.

    Only `open` items change: resolved and already auto-closed items are left as is.
    """
    raised_keys = {(f.entity_type, f.entity_ref, f.reason_code) for f in raised}
    codes = sorted(reason_codes)
    # Placeholders only, one per code; the codes themselves are bound.
    placeholders = ", ".join("?" for _ in codes)
    rows = conn.execute(
        f"""
        SELECT id, entity_type, entity_ref, reason_code
        FROM review_items
        WHERE status = 'open' AND reason_code IN ({placeholders})
        ORDER BY id
        """,
        codes,
    ).fetchall()
    stale = [
        (item_id,)
        for item_id, entity_type, entity_ref, reason_code in rows
        if (entity_type, entity_ref, reason_code) not in raised_keys
    ]
    conn.executemany(
        "UPDATE review_items SET status = 'auto_closed' WHERE id = ?", stale
    )
    return len(stale)


def list_open_review_items(conn: sqlite3.Connection) -> list[ReviewFlag]:
    """Return the open review items, ordered by reason_code, then entity_ref."""
    rows = conn.execute(
        """
        SELECT entity_type, entity_ref, reason_code, details
        FROM review_items
        WHERE status = 'open'
        ORDER BY reason_code, entity_ref, entity_type
        """
    ).fetchall()
    return [
        ReviewFlag(
            EntityType(entity_type), entity_ref, ReasonCode(reason_code), details
        )
        for entity_type, entity_ref, reason_code, details in rows
    ]


def count_rows(conn: sqlite3.Connection) -> dict[str, int]:
    """Return the number of rows in each table, keyed by table name in TABLES order."""
    counts: dict[str, int] = {}
    for table in TABLES:
        # Identifiers can't be bound; `table` only ever comes from TABLES.
        (count,) = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        counts[table] = count
    return counts


def insert_message_if_new(conn: sqlite3.Connection, message: MessageRow) -> bool:
    """Store the message unless its message_id exists; messages are immutable."""
    cursor = conn.execute(
        """
        INSERT INTO messages (message_id, booking_id, text)
        VALUES (?, ?, ?)
        ON CONFLICT (message_id) DO NOTHING
        """,
        (message.message_id, message.booking_id, message.text),
    )
    return cursor.rowcount == 1


def list_unclassified_messages(conn: sqlite3.Connection) -> list[MessageRow]:
    """Return the messages with no category yet, ordered by message_id."""
    rows = conn.execute(
        """
        SELECT message_id, booking_id, text
        FROM messages
        WHERE category IS NULL
        ORDER BY message_id
        """
    ).fetchall()
    return [MessageRow(*row) for row in rows]


def count_classified_messages(conn: sqlite3.Connection) -> int:
    """Return how many stored messages already have a category."""
    row = conn.execute(
        "SELECT count(*) FROM messages WHERE category IS NOT NULL"
    ).fetchone()
    count: int = row[0]
    return count


def save_classification(
    conn: sqlite3.Connection,
    message_id: str,
    classification: Classification,
    classifier_name: str,
) -> None:
    """Write a classification once; an already classified message is left as is."""
    conn.execute(
        """
        UPDATE messages
        SET category = ?, intents = ?, confidence = ?, reason = ?, classifier = ?
        WHERE message_id = ? AND category IS NULL
        """,
        (
            classification.category,
            json.dumps([intent.value for intent in classification.intents]),
            classification.confidence,
            classification.reason,
            classifier_name,
            message_id,
        ),
    )


def load_booking_context(
    conn: sqlite3.Connection, booking_id: str
) -> BookingContext | None:
    """Return one booking's ledger facts and its events, or None if it doesn't exist."""
    booking = conn.execute(
        """
        SELECT source_status, status, amount_usd_cents
        FROM bookings
        WHERE booking_id = ?
        """,
        (booking_id,),
    ).fetchone()
    if booking is None:
        return None
    events = conn.execute(
        """
        SELECT event_id, amount_usd_cents, outcome
        FROM payment_events
        WHERE booking_id = ?
        ORDER BY event_id
        """,
        (booking_id,),
    ).fetchall()
    source_status, status, amount_usd_cents = booking
    return BookingContext(
        booking_id,
        source_status,
        status,
        amount_usd_cents,
        tuple(EventOutcome(*event) for event in events),
    )
