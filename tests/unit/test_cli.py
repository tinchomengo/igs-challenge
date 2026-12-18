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
    monkeypatch.setattr(cli, "MESSAGES_PATH", INPUT_DIR / "mensajes_clientes.csv")

    assert cli.main(["--offline", "--reset"]) == 0
    assert cli.main(["--offline", "--reset"]) == 0

    output = capsys.readouterr().out
    assert output.count("customers_inserted: 19") == 2
    assert output.count("customers_existing: 0") == 2
    assert output.count("events_new: 10") == 2
    assert output.count("classified: 10") == 2


def test_main_without_reset_inserts_nothing_on_rerun(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(cli, "DB_PATH", tmp_path / "var" / "app.db")
    monkeypatch.setattr(cli, "BOOKINGS_PATH", INPUT_DIR / "reservas.csv")
    monkeypatch.setattr(cli, "PAYMENTS_PATH", INPUT_DIR / "avisos_de_pago.json")
    monkeypatch.setattr(cli, "MESSAGES_PATH", INPUT_DIR / "mensajes_clientes.csv")

    cli.main(["--offline"])
    capsys.readouterr()
    cli.main(["--offline"])

    output = capsys.readouterr().out
    assert "customers_inserted: 0" in output
    assert "customers_existing: 19" in output
    assert "events_new: 0" in output
    assert "events_already_stored: 11" in output
    assert "  classified: 0" in output
    assert "already_classified: 10" in output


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
