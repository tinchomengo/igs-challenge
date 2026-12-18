"""Command line: argparse, the three stages, and the Rich run summary (spec §2).

The summary is deterministic (no timestamps, stable ordering) and prints only
counters, row counts and stored review details: never message text or emails
(NFR-5).
"""

import argparse
import sys
from dataclasses import asdict
from pathlib import Path

from rich.console import Console
from rich.table import Table
from rich.text import Text

from igs.adapters.classifiers import MissingConfigError, build_classifier
from igs.adapters.db import connect, count_rows, list_open_review_items
from igs.domain.models import ReasonCode, ReviewFlag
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

Counters = CustomersAndBookingsCounters | PaymentsCounters | MessagesCounters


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


def main(argv: list[str] | None = None, console: Console | None = None) -> int:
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
        before = count_rows(conn)
        stages: list[tuple[str, Counters]] = [
            ("Customers and bookings", run_customers_and_bookings(conn, BOOKINGS_PATH)),
            ("Payments", run_payments(conn, PAYMENTS_PATH)),
            ("Messages", run_messages(conn, MESSAGES_PATH, classifier)),
        ]
        after = count_rows(conn)
        queue = list_open_review_items(conn)
    finally:
        conn.close()

    mode = "offline (keyword classifier)" if args.offline else f"LLM {classifier.name}"
    console = console or Console()
    console.print(Text(f"Mode: {mode} · Database: {DB_PATH}"), soft_wrap=True)
    for title, counters in stages:
        console.print(_stage_table(title, counters))
    console.print(_database_table(before, after))
    console.print(_queue_table(queue))
    return 0


def group_by_reason_code(
    items: list[ReviewFlag],
) -> list[tuple[ReasonCode, list[ReviewFlag]]]:
    """Group review items by reason code, in pipeline order, items by entity_ref.

    Pipeline order is the ReasonCode declaration order: booking, payment, message.
    """
    order = {code: index for index, code in enumerate(ReasonCode)}
    groups: dict[ReasonCode, list[ReviewFlag]] = {}
    for item in sorted(items, key=lambda i: (order[i.reason_code], i.entity_ref)):
        groups.setdefault(item.reason_code, []).append(item)
    return list(groups.items())


def _stage_table(title: str, counters: Counters) -> Table:
    table = Table(title=title, title_justify="left")
    table.add_column("Counter")
    table.add_column("Count", justify="right")
    for name, value in asdict(counters).items():
        table.add_row(name, str(value))
    return table


def _database_table(before: dict[str, int], after: dict[str, int]) -> Table:
    table = Table(title="Database", title_justify="left")
    table.add_column("Table")
    for column in ("Before", "After", "Difference"):
        table.add_column(column, justify="right")
    for name, count_before in before.items():
        difference = after[name] - count_before
        table.add_row(
            name,
            str(count_before),
            str(after[name]),
            f"{difference:+d}" if difference else "0",
        )
    return table


def _queue_table(queue: list[ReviewFlag]) -> Table | Text:
    if not queue:
        return Text("Open review queue: empty")
    table = Table(title=f"Open review queue: {len(queue)} items", title_justify="left")
    table.add_column("Reason code")
    table.add_column("Entity")
    table.add_column("Details")
    for code, items in group_by_reason_code(queue):
        for index, item in enumerate(items):
            # Details are stored data: Text keeps Rich from reading them as markup.
            label = f"{code} ({len(items)})" if index == 0 else ""
            table.add_row(label, Text(item.entity_ref), Text(item.details))
        table.add_section()
    return table
