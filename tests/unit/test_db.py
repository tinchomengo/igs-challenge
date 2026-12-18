from pathlib import Path

from igs.adapters.db import connect

TABLES = {"customers", "bookings", "payment_events", "messages", "review_items"}


def _db_path(tmp_path: Path) -> Path:
    return tmp_path / "nested" / "app.db"


def test_connect_applies_schema_twice_without_error(tmp_path: Path) -> None:
    connect(_db_path(tmp_path)).close()
    connect(_db_path(tmp_path)).close()

    assert _db_path(tmp_path).exists()


def test_connect_creates_all_tables(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    rows = conn.execute(
        "SELECT name FROM sqlite_master"
        " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
    ).fetchall()
    conn.close()

    assert {name for (name,) in rows} == TABLES


def test_connect_creates_no_sqlite_sequence(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    rows = conn.execute(
        "SELECT name FROM sqlite_master WHERE name = 'sqlite_sequence'"
    ).fetchall()
    conn.close()

    assert rows == []


def test_connect_enables_foreign_keys(tmp_path: Path) -> None:
    conn = connect(_db_path(tmp_path))
    (enabled,) = conn.execute("PRAGMA foreign_keys").fetchone()
    conn.close()

    assert enabled == 1
