import argparse
from dataclasses import asdict
from pathlib import Path

from igs.adapters.db import connect
from igs.pipeline import (
    CustomersAndBookingsCounters,
    PaymentsCounters,
    run_customers_and_bookings,
    run_payments,
)

DB_PATH = Path("var/app.db")
BOOKINGS_PATH = Path("data/input/reservas.csv")
PAYMENTS_PATH = Path("data/input/avisos_de_pago.json")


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
    if args.reset:
        DB_PATH.unlink(missing_ok=True)

    conn = connect(DB_PATH)
    try:
        bookings_counters = run_customers_and_bookings(conn, BOOKINGS_PATH)
        payments_counters = run_payments(conn, PAYMENTS_PATH)
    finally:
        conn.close()

    _print_counters("customers and bookings", bookings_counters)
    _print_counters("payments", payments_counters)
    return 0


def _print_counters(
    title: str, counters: CustomersAndBookingsCounters | PaymentsCounters
) -> None:
    print(title)
    for name, value in asdict(counters).items():
        print(f"  {name}: {value}")
