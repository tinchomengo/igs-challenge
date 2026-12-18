import argparse
from dataclasses import asdict
from pathlib import Path

from igs.adapters.db import connect
from igs.pipeline import run_customers_and_bookings

DB_PATH = Path("var/app.db")
BOOKINGS_PATH = Path("data/input/reservas.csv")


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
        counters = run_customers_and_bookings(conn, BOOKINGS_PATH)
    finally:
        conn.close()

    print("customers and bookings")
    for name, value in asdict(counters).items():
        print(f"  {name}: {value}")
    return 0
