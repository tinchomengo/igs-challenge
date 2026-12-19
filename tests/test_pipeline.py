"""Acceptance and idempotency on the real input files (spec §9, §10)."""

import json
import shutil
import sqlite3
from collections.abc import Iterator
from pathlib import Path

import pytest

from igs.adapters.classifiers import ClassificationError, KeywordClassifier
from igs.adapters.db import connect, list_open_review_items
from igs.adapters.sources import read_messages
from igs.domain.models import Category, Classification
from igs.pipeline import (
    CustomersAndBookingsCounters,
    MessagesCounters,
    PaymentsCounters,
    run_customers_and_bookings,
    run_messages,
    run_payments,
)

INPUT_DIR = Path(__file__).resolve().parents[1] / "data/input"
BOOKINGS_PATH = INPUT_DIR / "reservas.csv"
PAYMENTS_PATH = INPUT_DIR / "avisos_de_pago.json"
MESSAGES_PATH = INPUT_DIR / "mensajes_clientes.csv"


class SpyClassifier:
    """Wraps KeywordClassifier, counts calls and can fail on chosen texts."""

    name = KeywordClassifier.name

    def __init__(self, failing_texts: frozenset[str] = frozenset()) -> None:
        self._inner = KeywordClassifier()
        self._failing_texts = failing_texts
        self.calls = 0

    def classify(self, text: str) -> Classification:
        self.calls += 1
        if text in self._failing_texts:
            raise ClassificationError("simulated failure")
        return self._inner.classify(text)


def _message_text(message_id: str) -> str:
    return next(
        m.text for m in read_messages(MESSAGES_PATH) if m.message_id == message_id
    )


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "app.db")
    yield connection
    connection.close()


def _run_all(
    conn: sqlite3.Connection, classifier: SpyClassifier | None = None
) -> tuple[CustomersAndBookingsCounters, PaymentsCounters, MessagesCounters]:
    return (
        run_customers_and_bookings(conn, BOOKINGS_PATH),
        run_payments(conn, PAYMENTS_PATH),
        run_messages(conn, MESSAGES_PATH, classifier or SpyClassifier()),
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
    )


def test_payments_counters(conn: sqlite3.Connection) -> None:
    _, counters, _ = _run_all(conn)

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
        " WHERE entity_type != 'message'"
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


def test_messages_counters(conn: sqlite3.Connection) -> None:
    *_, counters = _run_all(conn)

    assert counters == MessagesCounters(classified=10, already_classified=0, failed=0)
    items = conn.execute(
        "SELECT entity_ref, reason_code FROM review_items WHERE entity_type = 'message'"
    ).fetchall()
    assert sorted(items) == [
        ("M-02", "sensitive_category"),
        ("M-04", "sensitive_category"),
        ("M-05", "low_confidence"),
        ("M-06", "multiple_intents"),
        ("M-06", "sensitive_category"),
        ("M-07", "sensitive_category"),
        ("M-09", "sensitive_category"),
    ]


def test_fr6_every_message_gets_an_enum_category(conn: sqlite3.Connection) -> None:
    _run_all(conn)

    rows = conn.execute(
        "SELECT category, intents, confidence, reason, classifier FROM messages"
    ).fetchall()
    assert len(rows) == 10
    for category, intents, confidence, reason, classifier in rows:
        assert category in set(Category)
        assert category in json.loads(intents)
        assert 0 <= confidence <= 1
        assert reason
        assert classifier == "keyword"


def test_fr7_flags_uncertain_and_sensitive_messages(
    conn: sqlite3.Connection,
) -> None:
    _run_all(conn)

    items = set(
        conn.execute(
            "SELECT entity_ref, reason_code FROM review_items"
            " WHERE entity_type = 'message'"
        ).fetchall()
    )
    assert ("M-06", "multiple_intents") in items
    for message_id in ["M-02", "M-04", "M-07", "M-09"]:
        assert (message_id, "sensitive_category") in items


def _message_details(conn: sqlite3.Connection, message_id: str) -> str:
    return str(
        _scalar(
            conn,
            "SELECT details FROM review_items"
            " WHERE entity_ref = ? AND reason_code = 'sensitive_category'",
            message_id,
        )
    )


def test_message_details_carry_booking_context(conn: sqlite3.Connection) -> None:
    _run_all(conn)

    m04 = _message_details(conn, "M-04")
    assert "R-1005: source pending_payment, status confirmed" in m04
    assert "evt_002 applied" in m04
    m09 = _message_details(conn, "M-09")
    assert "R-1017: source confirmed" in m09
    assert "0 payment events" in m09


def test_message_details_never_contain_message_text(
    conn: sqlite3.Connection,
) -> None:
    _run_all(conn)

    details = [row[0] for row in conn.execute("SELECT details FROM review_items")]
    for message in read_messages(MESSAGES_PATH):
        assert not any(message.text in text for text in details)


def test_pipeline_rerun_changes_nothing(conn: sqlite3.Connection) -> None:
    _, first, _ = _run_all(conn)
    first_dump = list(conn.iterdump())

    spy = SpyClassifier()
    bookings, second, messages = _run_all(conn, spy)

    assert list(conn.iterdump()) == first_dump
    assert second.events_new == 0
    assert second.events_already_stored == 11
    assert second.auto_closed == 0
    assert (second.applied, second.overpayment) == (first.applied, first.overpayment)
    assert spy.calls == 0
    assert messages == MessagesCounters(classified=0, already_classified=10, failed=0)
    assert bookings.auto_closed == 0


def test_installment_completing_r1018_auto_closes_partial_payment(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    # Copies only: data/input/ is never edited.
    inputs = tmp_path / "input"
    inputs.mkdir()
    for source in (BOOKINGS_PATH, PAYMENTS_PATH, MESSAGES_PATH):
        shutil.copy(source, inputs / source.name)
    bookings_path = inputs / BOOKINGS_PATH.name
    payments_path = inputs / PAYMENTS_PATH.name
    messages_path = inputs / MESSAGES_PATH.name

    run_customers_and_bookings(conn, bookings_path)
    run_payments(conn, payments_path)
    run_messages(conn, messages_path, SpyClassifier())
    assert len(list_open_review_items(conn)) == 15

    events = json.loads(payments_path.read_text(encoding="utf-8"))
    events.append(
        {
            "evento_id": "evt_011",
            "reserva_id": "R-1018",
            "monto_usd": 1200,
            "estado": "aprobado",
            "fecha": "2026-12-13T10:00:00Z",
        }
    )
    payments_path.write_text(json.dumps(events), encoding="utf-8")

    bookings = run_customers_and_bookings(conn, bookings_path)
    payments = run_payments(conn, payments_path)
    run_messages(conn, messages_path, SpyClassifier())

    assert (
        _scalar(conn, "SELECT status FROM bookings WHERE booking_id = 'R-1018'")
        == "confirmed"
    )
    assert (
        _scalar(
            conn,
            "SELECT status FROM review_items"
            " WHERE entity_ref = 'R-1018' AND reason_code = 'partial_payment'",
        )
        == "auto_closed"
    )
    assert len(list_open_review_items(conn)) == 14
    assert (payments.events_new, payments.auto_closed) == (1, 1)
    assert bookings.auto_closed == 0


def test_failed_message_stays_unclassified_and_is_retried(
    conn: sqlite3.Connection,
) -> None:
    failing = SpyClassifier(failing_texts=frozenset({_message_text("M-03")}))
    *_, first = _run_all(conn, failing)

    assert first == MessagesCounters(classified=9, already_classified=0, failed=1)
    assert (
        _scalar(conn, "SELECT category FROM messages WHERE message_id = 'M-03'") is None
    )
    assert (
        _scalar(conn, "SELECT count(*) FROM messages WHERE category IS NOT NULL") == 9
    )

    retry = SpyClassifier()
    *_, second = _run_all(conn, retry)

    assert retry.calls == 1
    assert second == MessagesCounters(classified=1, already_classified=9, failed=0)
    assert (
        _scalar(conn, "SELECT category FROM messages WHERE message_id = 'M-03'")
        == "trip_inquiry"
    )
