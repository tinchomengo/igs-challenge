"""The pipeline stages: read inputs, apply domain rules, write in one transaction."""

import sqlite3
from dataclasses import dataclass
from pathlib import Path

from igs.adapters.db import (
    customer_id_by_key,
    insert_customer_if_new,
    upsert_booking,
    upsert_review_item,
)
from igs.adapters.sources import read_bookings
from igs.domain.bookings import dedupe_rows, prepare_booking


@dataclass
class CustomersAndBookingsCounters:
    customers_inserted: int = 0
    customers_existing: int = 0
    bookings_upserted: int = 0
    duplicate_rows: int = 0
    flagged: int = 0


def run_customers_and_bookings(
    conn: sqlite3.Connection, bookings_path: str | Path
) -> CustomersAndBookingsCounters:
    """Stage 1 (spec §7.3): load customers and bookings, flag bad data."""
    deduped = dedupe_rows(read_bookings(bookings_path))
    counters = CustomersAndBookingsCounters(duplicate_rows=deduped.duplicate_rows)
    counted_keys: set[str] = set()

    with conn:
        for flag in deduped.flags:
            upsert_review_item(conn, flag)
            counters.flagged += 1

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
                counters.flagged += 1

    return counters
