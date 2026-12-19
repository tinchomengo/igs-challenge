"""The pipeline stages: read inputs, apply domain rules, write in one transaction."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from igs.adapters.classifiers import ClassificationError, MessageClassifier
from igs.adapters.db import (
    auto_close_review_items,
    count_classified_messages,
    customer_id_by_key,
    insert_customer_if_new,
    insert_message_if_new,
    insert_payment_event_if_new,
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
from igs.adapters.sources import read_bookings, read_messages, read_payment_events
from igs.domain.bookings import dedupe_rows, prepare_booking
from igs.domain.models import (
    BOOKING_STAGE_CODES,
    RECONCILE_CODES,
    Outcome,
    PaymentEvent,
    ReviewFlag,
)
from igs.domain.payments import (
    event_id_conflict_flag,
    prepare_payment_event,
    reconcile,
)
from igs.domain.review import describe_booking_context, review_message


@dataclass
class CustomersAndBookingsCounters:
    customers_inserted: int = 0
    customers_existing: int = 0
    bookings_upserted: int = 0
    duplicate_rows: int = 0
    auto_closed: int = 0


@dataclass
class PaymentsCounters:
    events_new: int = 0
    events_already_stored: int = 0
    applied: int = 0
    overpayment: int = 0
    orphan: int = 0
    on_cancelled: int = 0
    rejected: int = 0
    pending: int = 0
    unverifiable: int = 0
    auto_closed: int = 0


@dataclass
class MessagesCounters:
    classified: int = 0
    already_classified: int = 0
    failed: int = 0


def run_customers_and_bookings(
    conn: sqlite3.Connection, bookings_path: str | Path
) -> CustomersAndBookingsCounters:
    """Stage 1 (spec §7.3): load customers and bookings, flag bad data.

    Every flag is recomputed from the whole sheet, so open stage-1 items that
    aren't raised this run are auto-closed in the same transaction.
    """
    deduped = dedupe_rows(read_bookings(bookings_path))
    counters = CustomersAndBookingsCounters(duplicate_rows=deduped.duplicate_rows)
    counted_keys: set[str] = set()
    raised: list[ReviewFlag] = list(deduped.flags)

    with conn:
        for flag in deduped.flags:
            upsert_review_item(conn, flag)

        for row in deduped.rows:
            prepared = prepare_booking(row)
            customer_id = None
            if prepared.customer is not None:
                dedup_key = prepared.customer.dedup_key
                is_inserted = insert_customer_if_new(conn, prepared.customer)
                # Count each distinct customer once per run: inserted the first
                # time its key is written, existing if it was stored before.
                if dedup_key not in counted_keys:
                    counted_keys.add(dedup_key)
                    if is_inserted:
                        counters.customers_inserted += 1
                    else:
                        counters.customers_existing += 1
                customer_id = customer_id_by_key(conn, dedup_key)

            upsert_booking(conn, prepared.booking, customer_id)
            counters.bookings_upserted += 1

            for flag in prepared.flags:
                upsert_review_item(conn, flag)
            raised.extend(prepared.flags)

        counters.auto_closed = auto_close_review_items(
            conn, BOOKING_STAGE_CODES, raised
        )

    return counters


def run_payments(
    conn: sqlite3.Connection, payments_path: str | Path
) -> PaymentsCounters:
    """Stage 2 (spec §7.4): store events once, then reconcile from all of them.

    Events are facts and are only inserted. Outcomes and booking statuses are
    derived state: recomputed for every booking and every orphan booking_id on
    each run, then written in place, so re-runs and late corrections converge.
    Open reconcile items that aren't raised this run are auto-closed in the same
    transaction; `event_id_conflict` never is.
    """
    events = [prepare_payment_event(row) for row in read_payment_events(payments_path)]
    counters = PaymentsCounters()
    raised: list[ReviewFlag] = []

    with conn:
        for event in events:
            if insert_payment_event_if_new(conn, event):
                counters.events_new += 1
                continue
            counters.events_already_stored += 1
            if payment_event_raw_json(conn, event.event_id) != event.raw_json:
                upsert_review_item(conn, event_id_conflict_flag(event.event_id))

        events_by_booking: dict[str, list[PaymentEvent]] = {}
        for stored in load_payment_events(conn):
            events_by_booking.setdefault(stored.booking_id, []).append(stored)

        bookings = load_bookings(conn)
        known_ids = {booking.booking_id for booking in bookings}
        groups = [
            (booking, events_by_booking.get(booking.booking_id, []))
            for booking in bookings
        ] + [
            (None, events_by_booking[booking_id])
            for booking_id in sorted(events_by_booking.keys() - known_ids)
        ]

        for booking, booking_events in groups:
            result = reconcile(booking, booking_events)
            for event_id, outcome in result.outcomes.items():
                update_payment_event_outcome(conn, event_id, outcome)
                _count_outcome(counters, outcome)
            if booking is not None and result.status is not None:
                update_booking_status(conn, booking.booking_id, result.status)
            for flag in result.flags:
                upsert_review_item(conn, flag)
            raised.extend(result.flags)

        counters.auto_closed = auto_close_review_items(conn, RECONCILE_CODES, raised)

    return counters


def run_messages(
    conn: sqlite3.Connection,
    messages_path: str | Path,
    classifier: MessageClassifier,
) -> MessagesCounters:
    """Stage 3 (spec §7.5): classify each new message once, flag what needs a person.

    The classifier is called outside any transaction (it may be a slow network
    call); each message's classification and review items commit together. A
    failed message stays unclassified, so the next run retries only that one.
    """
    messages = read_messages(messages_path)
    with conn:
        for message in messages:
            insert_message_if_new(conn, message)

    counters = MessagesCounters(already_classified=count_classified_messages(conn))
    for message in list_unclassified_messages(conn):
        try:
            classification = classifier.classify(message.text)
        except ClassificationError:
            counters.failed += 1
            continue

        context = load_booking_context(conn, message.booking_id)
        flags = review_message(
            message.message_id,
            classification,
            describe_booking_context(message.booking_id, context),
        )
        with conn:
            save_classification(
                conn, message.message_id, classification, classifier.name
            )
            for flag in flags:
                upsert_review_item(conn, flag)
        counters.classified += 1

    return counters


def _count_outcome(counters: PaymentsCounters, outcome: Outcome) -> None:
    """Counter fields are named after the Outcome values."""
    setattr(counters, outcome.value, getattr(counters, outcome.value) + 1)


# CI demo: this PR will be closed without merging.
