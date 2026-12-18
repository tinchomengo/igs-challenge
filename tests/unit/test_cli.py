from pathlib import Path

import pytest

from igs import cli
from igs.cli import build_parser

INPUT_DIR = Path(__file__).resolve().parents[2] / "data/input"


def test_parser_accepts_offline_and_reset() -> None:
    args = build_parser().parse_args(["--offline", "--reset"])

    assert args.offline is True
    assert args.reset is True


def test_main_reset_starts_from_an_empty_database(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "DB_PATH", tmp_path / "var" / "app.db")
    monkeypatch.setattr(cli, "BOOKINGS_PATH", INPUT_DIR / "reservas.csv")
    monkeypatch.setattr(cli, "PAYMENTS_PATH", INPUT_DIR / "avisos_de_pago.json")

    assert cli.main(["--reset"]) == 0
    assert cli.main(["--reset"]) == 0

    output = capsys.readouterr().out
    assert output.count("customers_inserted: 19") == 2
    assert output.count("customers_existing: 0") == 2
    assert output.count("events_new: 10") == 2


def test_main_without_reset_inserts_nothing_on_rerun(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "DB_PATH", tmp_path / "var" / "app.db")
    monkeypatch.setattr(cli, "BOOKINGS_PATH", INPUT_DIR / "reservas.csv")
    monkeypatch.setattr(cli, "PAYMENTS_PATH", INPUT_DIR / "avisos_de_pago.json")

    cli.main([])
    capsys.readouterr()
    cli.main([])

    output = capsys.readouterr().out
    assert "customers_inserted: 0" in output
    assert "customers_existing: 19" in output
    assert "events_new: 0" in output
    assert "events_already_stored: 11" in output
