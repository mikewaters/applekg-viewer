"""Helpers for Core Data SQLite stores (knowledgeC, interactionC, Photos).

Core Data names tables Z<ENTITY>, columns Z<ATTRIBUTE>, keeps the primary key in
Z_PK and the entity number in Z_ENT (names in Z_PRIMARYKEY). Many-to-many link
tables are named Z_<n><RELATION> and their column names carry entity numbers
that change between OS versions, so we find them by suffix. Dates are Cocoa
seconds.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from typing import Any

from . import codec


def tables(con: sqlite3.Connection) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def columns(con: sqlite3.Connection, table: str) -> list[str]:
    return [r[1] for r in con.execute(f'PRAGMA table_info("{table}")')]


def entity_names(con: sqlite3.Connection) -> dict[int, str]:
    if "Z_PRIMARYKEY" not in tables(con):
        return {}
    return {r[0]: r[1] for r in con.execute("SELECT Z_ENT, Z_NAME FROM Z_PRIMARYKEY")}


def link_table(con: sqlite3.Connection, suffix: str) -> tuple[str, list[str]] | None:
    """Find a link table Z_<n><SUFFIX>; returns (name, columns)."""
    pat = re.compile(rf"^Z_\d+{re.escape(suffix)}$")
    for t in sorted(tables(con)):
        if pat.match(t):
            return t, columns(con, t)
    return None


def col_ending(cols: list[str], suffix: str) -> str | None:
    return next((c for c in cols if c.endswith(suffix)), None)


def select_existing(con: sqlite3.Connection, table: str, wanted: list[str], extra_where: str = "") -> Iterator[dict[str, Any]]:
    """SELECT only the wanted columns that exist; missing ones come back as None."""
    have = set(columns(con, table))
    present = [c for c in wanted if c in have]
    if not present:
        return
    sql = f'SELECT {", ".join(f"{chr(34)}{c}{chr(34)}" for c in present)} FROM "{table}" {extra_where}'
    for row in con.execute(sql):
        d = dict.fromkeys(wanted)
        d.update(zip(present, tuple(row)))
        yield d


def date(v: Any):
    return codec.cocoa(v)
