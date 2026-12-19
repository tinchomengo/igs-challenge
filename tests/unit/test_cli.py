import re
import sqlite3
from io import StringIO
from pathlib import Path

import pytest
from rich.console import Console

from igs import cli
from igs.adapters.sources import read_messages
from igs.cli import build_parser, group_by_reason_code
from igs.domain.models import EntityType, ReasonCode, ReviewFlag

INPUT_DIR = Path(__file__).resolve().parents[2] / "data/input"
CONSOLE_WIDTH = 160
"""Fixed so rendered rows wrap the same way on every machine."""

TABLE_ROWS_FIRST_RUN = {
    "customers": 19,
    "bookings": 22,
    "payment_events": 10,
    "messages": 10,
    "review_items": 15,
}


@pytest.fixture
def db_path(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    path = tmp_path / "var" / "app.db"
    monkeypatch.setattr(cli, "DB_PATH", path)
    monkeypatch.setattr(cli, "BOOKINGS_PATH", INPUT_DIR / "reservas.csv")
    monkeypatch.setattr(cli, "PAYMENTS_PATH", INPUT_DIR / "avisos_de_pago.json")
    monkeypatch.setattr(cli, "MESSAGES_PATH", INPUT_DIR / "mensajes_clientes.csv")
    return path


def _run(argv: list[str]) -> str:
    buffer = StringIO()
    console = Console(file=buffer, width=CONSOLE_WIDTH, color_system=None)
    assert cli.main(argv, console) == 0
    return buffer.getvalue()


def _row_cells(line: str) -> list[str]:
    return [cell.strip() for cell in line.strip().strip("│").split("│")]


def _all_cells(output: str, label: str) -> list[list[str]]:
    """The cells of every table row whose first cell is `label`, in output order."""
    return [
        _row_cells(line)
        for line in output.splitlines()
        if line.startswith("│") and _row_cells(line)[0] == label
    ]


def _cells(output: str, label: str) -> list[str]:
    """The cells of the first table row whose first cell is `label`."""
    rows = _all_cells(output, label)
    if not rows:
        raise AssertionError(f"no row {label!r}")
    return rows[0]


def _queue_section(output: str) -> str:
    return output[output.index("Open review queue") :]


def _parse_queue(output: str) -> tuple[dict[str, int], set[tuple[str, str]]]:
    """Counts per reason code and the (reason_code, entity_ref) pairs listed."""
    counts: dict[str, int] = {}
    pairs: set[tuple[str, str]] = set()
    code = ""
    for line in _queue_section(output).splitlines():
        if not line.startswith("│"):
            continue
        reason, entity, _ = _row_cells(line)
        if reason:
            match = re.fullmatch(r"(\w+) \((\d+)\)", reason)
            assert match is not None, reason
            code = match[1]
            counts[code] = int(match[2])
        if entity:
            pairs.add((code, entity))
    return counts, pairs


def test_parser_accepts_offline_and_reset() -> None:
    args = build_parser().parse_args(["--offline", "--reset"])

    assert args.offline is True
    assert args.reset is True


def test_main_first_run_shows_counters_and_database_rows(db_path: Path) -> None:
    output = _run(["--offline"])

    assert output.splitlines()[0] == (
        f"Mode: offline (keyword classifier) · Database: {db_path}"
    )
    expected_counters = {
        "customers_inserted": 19,
        "customers_existing": 0,
        "bookings_upserted": 22,
        "duplicate_rows": 1,
        "events_new": 10,
        "events_already_stored": 1,
        "applied": 5,
        "overpayment": 1,
        "orphan": 1,
        "on_cancelled": 1,
        "rejected": 1,
        "pending": 1,
        "unverifiable": 0,
        "classified": 10,
        "already_classified": 0,
        "failed": 0,
    }
    for name, value in expected_counters.items():
        assert _cells(output, name) == [name, str(value)]
    for table, rows in TABLE_ROWS_FIRST_RUN.items():
        assert _cells(output, table) == [table, "0", str(rows), f"+{rows}"]
    assert "flagged" not in output


def test_main_rerun_shows_zero_difference_and_same_queue(db_path: Path) -> None:
    first = _run(["--offline"])
    second = _run(["--offline"])

    for table, rows in TABLE_ROWS_FIRST_RUN.items():
        assert _cells(second, table) == [table, str(rows), str(rows), "0"]
    assert _cells(second, "customers_inserted") == ["customers_inserted", "0"]
    assert _cells(second, "events_new") == ["events_new", "0"]
    assert _cells(second, "classified") == ["classified", "0"]
    assert _queue_section(second) == _queue_section(first)


def test_main_shows_auto_closed_in_stage_1_and_2_tables(db_path: Path) -> None:
    for output in (_run(["--offline"]), _run(["--offline"])):
        assert _all_cells(output, "auto_closed") == [["auto_closed", "0"]] * 2


def test_main_reset_starts_from_an_empty_database(db_path: Path) -> None:
    for output in (_run(["--offline", "--reset"]), _run(["--offline", "--reset"])):
        for table, rows in TABLE_ROWS_FIRST_RUN.items():
            assert _cells(output, table) == [table, "0", str(rows), f"+{rows}"]


def test_main_queue_lists_every_open_item_grouped_by_reason_code(
    db_path: Path,
) -> None:
    output = _run(["--offline"])

    conn = sqlite3.connect(db_path)
    stored = conn.execute(
        "SELECT reason_code, entity_ref FROM review_items WHERE status = 'open'"
    ).fetchall()
    conn.close()
    counts, pairs = _parse_queue(output)

    assert "Open review queue: 15 items" in output
    assert pairs == set(stored)
    assert len(pairs) == 15
    assert counts == {
        "invalid_email": 2,
        "invalid_amount": 2,
        "orphan_payment": 1,
        "suspected_double_charge": 1,
        "payment_on_cancelled_booking": 1,
        "partial_payment": 1,
        "low_confidence": 1,
        "multiple_intents": 1,
        "sensitive_category": 5,
    }
    assert list(counts) == [code for code in ReasonCode if code in counts]


def test_main_output_never_contains_message_text_or_emails(db_path: Path) -> None:
    output = _run(["--offline"]) + _run(["--offline"])

    # Drop borders and collapse whitespace so a wrapped row can't hide a match.
    flat = " ".join(output.replace("│", " ").split())
    for message in read_messages(INPUT_DIR / "mensajes_clientes.csv"):
        assert " ".join(message.text.split()) not in flat
    assert "@" not in output


def test_group_by_reason_code_orders_by_pipeline_then_entity_ref() -> None:
    def flag(code: ReasonCode, ref: str) -> ReviewFlag:
        return ReviewFlag(EntityType.BOOKING, ref, code, "details")

    items = [
        flag(ReasonCode.SENSITIVE_CATEGORY, "M-09"),
        flag(ReasonCode.INVALID_EMAIL, "R-1014"),
        flag(ReasonCode.SENSITIVE_CATEGORY, "M-02"),
        flag(ReasonCode.ORPHAN_PAYMENT, "evt_006"),
        flag(ReasonCode.INVALID_EMAIL, "R-1006"),
    ]

    groups = group_by_reason_code(items)

    assert [(code, [i.entity_ref for i in group]) for code, group in groups] == [
        (ReasonCode.INVALID_EMAIL, ["R-1006", "R-1014"]),
        (ReasonCode.ORPHAN_PAYMENT, ["evt_006"]),
        (ReasonCode.SENSITIVE_CATEGORY, ["M-02", "M-09"]),
    ]


def test_group_by_reason_code_of_nothing_is_empty() -> None:
    assert group_by_reason_code([]) == []


def test_main_without_llm_env_fails_fast_and_writes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    db_dir = tmp_path / "var"
    monkeypatch.setattr(cli, "DB_PATH", db_dir / "app.db")
    for name in ("LLM_API_KEY", "LLM_BASE_URL", "LLM_MODEL"):
        monkeypatch.delenv(name, raising=False)

    exit_code = cli.main([])

    captured = capsys.readouterr()
    assert exit_code == 1
    assert "Set LLM_API_KEY, LLM_BASE_URL and LLM_MODEL" in captured.err
    assert "--offline" in captured.err
    assert captured.out == ""
    assert not db_dir.exists()
