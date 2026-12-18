import argparse
import sys
from dataclasses import asdict
from pathlib import Path

from igs.adapters.classifiers import MissingConfigError, build_classifier
from igs.adapters.db import connect
from igs.pipeline import (
    CustomersAndBookingsCounters,
    MessagesCounters,
    PaymentsCounters,
    run_customers_and_bookings,
    run_messages,
    run_payments,
)

DB_PATH = Path("var/app.db")
BOOKINGS_PATH = Path("data/input/reservas.csv")
PAYMENTS_PATH = Path("data/input/avisos_de_pago.json")
MESSAGES_PATH = Path("data/input/mensajes_clientes.csv")


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="igs",
        description="Load customers, reconcile payment events and classify messages.",
    )
    parser.add_argument(
        "--offline",
        action="store_true",
        help="use the keyword classifier instead of the LLM (no API key needed)",
    )
    parser.add_argument(
        "--reset",
        action="store_true",
        help="delete var/app.db before running",
    )
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    # Built before anything touches the database, so missing configuration
    # fails fast with nothing deleted or written.
    try:
        classifier = build_classifier(args.offline)
    except MissingConfigError as error:
        print(error, file=sys.stderr)
        return 1

    if args.reset:
        DB_PATH.unlink(missing_ok=True)

    conn = connect(DB_PATH)
    try:
        bookings_counters = run_customers_and_bookings(conn, BOOKINGS_PATH)
        payments_counters = run_payments(conn, PAYMENTS_PATH)
        messages_counters = run_messages(conn, MESSAGES_PATH, classifier)
    finally:
        conn.close()

    _print_counters("customers and bookings", bookings_counters)
    _print_counters("payments", payments_counters)
    _print_counters("messages", messages_counters)
    return 0


def _print_counters(
    title: str,
    counters: CustomersAndBookingsCounters | PaymentsCounters | MessagesCounters,
) -> None:
    print(title)
    for name, value in asdict(counters).items():
        print(f"  {name}: {value}")
