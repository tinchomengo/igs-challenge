"""Auto-close of review items, stage by stage, on small inputs in tmp_path."""

import csv
import json
import sqlite3
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest

from igs.adapters.classifiers import KeywordClassifier
from igs.adapters.db import connect, list_open_review_items
from igs.pipeline import run_customers_and_bookings, run_messages, run_payments

BOOKING_HEADER = (
    "reserva_id",
    "nombre",
    "email",
    "telefono",
    "viaje",
    "fecha_viaje",
    "monto_usd",
    "estado",
)
GOOD_EMAIL = "ana@gmail.com"


@pytest.fixture
def conn(tmp_path: Path) -> Iterator[sqlite3.Connection]:
    connection = connect(tmp_path / "app.db")
    yield connection
    connection.close()


def _write_bookings(
    path: Path, *, email: str = GOOD_EMAIL, amount: str = "2400"
) -> Path:
    """One booking, R-1, pending payment; email and amount vary per test."""
    with path.open("w", encoding="utf-8", newline="") as file:
        writer = csv.writer(file)
        writer.writerow(BOOKING_HEADER)
        writer.writerow(
            [
                "R-1",
                "Ana",
                email,
                "+54 9 11 5555-1201",
                "Wimbledon 2027",
                "2027-07-05",
                amount,
                "pendiente_pago",
            ]
        )
    return path


def _event(event_id: str, amount: int, minute: int) -> dict[str, Any]:
    return {
        "evento_id": event_id,
        "reserva_id": "R-1",
        "monto_usd": amount,
        "estado": "aprobado",
        "fecha": f"2026-12-10T14:{minute:02d}:00Z",
    }


def _write_payments(path: Path, events: list[dict[str, Any]]) -> Path:
    path.write_text(json.dumps(events), encoding="utf-8")
    return path


def _status(conn: sqlite3.Connection, entity_ref: str, reason_code: str) -> str:
    row = conn.execute(
        "SELECT status FROM review_items WHERE entity_ref = ? AND reason_code = ?",
        (entity_ref, reason_code),
    ).fetchone()
    assert row is not None, (entity_ref, reason_code)
    status: str = row[0]
    return status


def _details(conn: sqlite3.Connection, entity_ref: str, reason_code: str) -> str:
    row = conn.execute(
        "SELECT details FROM review_items WHERE entity_ref = ? AND reason_code = ?",
        (entity_ref, reason_code),
    ).fetchone()
    details: str = row[0]
    return details


def _resolve(conn: sqlite3.Connection, entity_ref: str, reason_code: str) -> None:
    """What a person does in the queue."""
    with conn:
        conn.execute(
            "UPDATE review_items SET status = 'resolved'"
            " WHERE entity_ref = ? AND reason_code = ?",
            (entity_ref, reason_code),
        )


def test_customers_and_bookings_auto_closes_fixed_email(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = tmp_path / "reservas.csv"
    first = run_customers_and_bookings(conn, _write_bookings(bookings, email="ana@"))
    assert _status(conn, "R-1", "invalid_email") == "open"

    second = run_customers_and_bookings(conn, _write_bookings(bookings))

    assert (first.auto_closed, second.auto_closed) == (0, 1)
    assert _status(conn, "R-1", "invalid_email") == "auto_closed"
    assert list_open_review_items(conn) == []


def test_customers_and_bookings_reopens_returning_problem(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = tmp_path / "reservas.csv"
    run_customers_and_bookings(conn, _write_bookings(bookings, email="ana@"))
    run_customers_and_bookings(conn, _write_bookings(bookings))

    third = run_customers_and_bookings(conn, _write_bookings(bookings, email=""))

    assert third.auto_closed == 0
    assert _status(conn, "R-1", "invalid_email") == "open"
    assert _details(conn, "R-1", "invalid_email").startswith("Email is missing")


def test_customers_and_bookings_keeps_resolved_item_resolved(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = tmp_path / "reservas.csv"
    run_customers_and_bookings(conn, _write_bookings(bookings, email="ana@"))
    _resolve(conn, "R-1", "invalid_email")

    still_raised = run_customers_and_bookings(conn, bookings)
    assert _status(conn, "R-1", "invalid_email") == "resolved"

    fixed = run_customers_and_bookings(conn, _write_bookings(bookings))

    assert (still_raised.auto_closed, fixed.auto_closed) == (0, 0)
    assert _status(conn, "R-1", "invalid_email") == "resolved"


def test_payments_auto_closes_partial_payment_when_paid_in_full(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    run_customers_and_bookings(conn, _write_bookings(tmp_path / "reservas.csv"))
    payments = tmp_path / "avisos.json"
    first = run_payments(conn, _write_payments(payments, [_event("evt_1", 1200, 0)]))
    assert _status(conn, "R-1", "partial_payment") == "open"

    second = run_payments(
        conn,
        _write_payments(payments, [_event("evt_1", 1200, 0), _event("evt_2", 1200, 5)]),
    )

    assert (first.auto_closed, second.auto_closed) == (0, 1)
    assert _status(conn, "R-1", "partial_payment") == "auto_closed"
    status = conn.execute("SELECT status FROM bookings WHERE booking_id = 'R-1'")
    assert status.fetchone() == ("confirmed",)


def test_payments_reopens_partial_payment_when_amount_grows(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = _write_bookings(tmp_path / "reservas.csv")
    payments = tmp_path / "avisos.json"
    installments = [_event("evt_1", 1200, 0), _event("evt_2", 1200, 5)]
    run_customers_and_bookings(conn, bookings)
    run_payments(conn, _write_payments(payments, installments[:1]))
    run_payments(conn, _write_payments(payments, installments))
    assert _status(conn, "R-1", "partial_payment") == "auto_closed"

    run_customers_and_bookings(conn, _write_bookings(bookings, amount="3600"))
    third = run_payments(conn, payments)

    assert third.auto_closed == 0
    assert _status(conn, "R-1", "partial_payment") == "open"
    assert _details(conn, "R-1", "partial_payment").endswith("$1,200.00 outstanding.")


def test_payments_keeps_resolved_double_charge_resolved(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = _write_bookings(tmp_path / "reservas.csv")
    payments = _write_payments(
        tmp_path / "avisos.json", [_event("evt_1", 2400, 0), _event("evt_2", 2400, 1)]
    )
    run_customers_and_bookings(conn, bookings)
    run_payments(conn, payments)
    _resolve(conn, "evt_2", "suspected_double_charge")

    still_raised = run_payments(conn, payments)
    assert _status(conn, "evt_2", "suspected_double_charge") == "resolved"

    # Doubling the booking amount makes evt_2 an installment: no longer raised.
    run_customers_and_bookings(conn, _write_bookings(bookings, amount="4800"))
    gone = run_payments(conn, payments)

    assert (still_raised.auto_closed, gone.auto_closed) == (0, 0)
    assert _status(conn, "evt_2", "suspected_double_charge") == "resolved"


def test_payments_never_auto_closes_event_id_conflict(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    run_customers_and_bookings(conn, _write_bookings(tmp_path / "reservas.csv"))
    payments = tmp_path / "avisos.json"
    original = _event("evt_1", 2400, 0)
    conflicting = _event("evt_1", 1200, 0)
    run_payments(conn, _write_payments(payments, [original, conflicting]))
    assert _status(conn, "evt_1", "event_id_conflict") == "open"

    second = run_payments(conn, _write_payments(payments, [original]))

    assert second.auto_closed == 0
    assert _status(conn, "evt_1", "event_id_conflict") == "open"


def test_messages_items_are_never_auto_closed(
    conn: sqlite3.Connection, tmp_path: Path
) -> None:
    bookings = _write_bookings(tmp_path / "reservas.csv")
    payments = _write_payments(tmp_path / "avisos.json", [_event("evt_1", 2400, 0)])
    messages = tmp_path / "mensajes.csv"
    messages.write_text(
        "mensaje_id,reserva_id,mensaje\nM-1,R-1,Quiero cancelar mi viaje.\n",
        encoding="utf-8",
    )
    run_customers_and_bookings(conn, bookings)
    run_payments(conn, payments)
    run_messages(conn, messages, KeywordClassifier())
    assert _status(conn, "M-1", "sensitive_category") == "open"

    stage_1 = run_customers_and_bookings(conn, bookings)
    stage_2 = run_payments(conn, payments)

    assert (stage_1.auto_closed, stage_2.auto_closed) == (0, 0)
    assert _status(conn, "M-1", "sensitive_category") == "open"
