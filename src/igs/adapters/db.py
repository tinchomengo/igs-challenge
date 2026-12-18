"""SQLite access. All SQL lives in this module."""

import sqlite3
from importlib.resources import files
from pathlib import Path


def connect(path: str | Path) -> sqlite3.Connection:
    """Open the database at `path`, creating parent folders and applying the schema."""
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    conn.execute("PRAGMA foreign_keys = ON")
    schema = files("igs.adapters").joinpath("schema.sql").read_text(encoding="utf-8")
    conn.executescript(schema)
    return conn
