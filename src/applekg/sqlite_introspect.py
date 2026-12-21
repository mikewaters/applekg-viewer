"""Describe a SQLite database: tables, columns, indexes, row counts. No row values."""

from __future__ import annotations

import sqlite3
from dataclasses import asdict, dataclass, field
from pathlib import Path

from .snapshot import open_readonly


@dataclass
class Column:
    name: str
    type: str
    pk: bool
    notnull: bool


@dataclass
class Table:
    name: str
    kind: str  # table | view | virtual
    rows: int | None
    columns: list[Column] = field(default_factory=list)


@dataclass
class DatabaseInfo:
    path: str
    ok: bool
    error: str | None = None
    user_version: int | None = None
    journal_mode: str | None = None
    tables: list[Table] = field(default_factory=list)

    def to_json(self) -> dict:
        return asdict(self)


def _q(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def describe(path: Path, count_rows: bool = True) -> DatabaseInfo:
    info = DatabaseInfo(path=str(path), ok=False)
    try:
        con = open_readonly(path)
    except sqlite3.Error as e:
        info.error = str(e)
        return info
    try:
        info.user_version = con.execute("PRAGMA user_version").fetchone()[0]
        info.journal_mode = con.execute("PRAGMA journal_mode").fetchone()[0]
        objs = con.execute(
            "SELECT name, type, sql FROM sqlite_master WHERE type IN ('table','view') "
            "AND name NOT LIKE 'sqlite_%' ORDER BY name"
        ).fetchall()
        for name, typ, sql in objs:
            kind = "virtual" if sql and sql.upper().startswith("CREATE VIRTUAL") else typ
            cols: list[Column] = []
            try:
                for c in con.execute(f"PRAGMA table_info({_q(name)})"):
                    cols.append(Column(c["name"], c["type"] or "", bool(c["pk"]), bool(c["notnull"])))
            except sqlite3.Error:
                pass
            rows = None
            if count_rows and typ == "table":
                try:
                    rows = con.execute(f"SELECT count(*) FROM {_q(name)}").fetchone()[0]
                except sqlite3.Error:
                    rows = None
            info.tables.append(Table(name, kind, rows, cols))
        info.ok = True
    except sqlite3.DatabaseError as e:
        info.error = str(e)
    finally:
        con.close()
    return info
