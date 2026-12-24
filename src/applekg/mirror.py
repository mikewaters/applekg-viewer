"""Mirror long-tail SQLite tables into DuckDB, one DuckDB schema per database.

Typed readers cover the core stores (graph, Biome, interactionC, knowledgeC,
Photos). Everything else (IntelligencePlatform Artifacts, Suggestions,
PersonalizationPortrait, Siri, Biome databases/ and sync.db, ontology.db, ...)
is copied table by table so higher-level tools can query it with SQL:

    <schema>.<table>  (snapshot VARCHAR, <the source columns>)

The schema name comes from the snapshot group and relative path, e.g.
``intelligence_platform/Artifacts/siri/remembers/view.db`` ->
``ip_artifacts_siri_remembers_view``. Column types are inferred from the
values (SQLite is dynamically typed): all-int -> BIGINT, numeric -> DOUBLE,
text -> VARCHAR, blob -> BLOB, mixed -> VARCHAR. Blobs are kept as-is; decode
them with ``applekg.codec.decode_blob``. FTS shadow tables and the -fullRebuild
twins are skipped.

``main.mirror_table`` lists every mirrored table.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from pathlib import Path

import duckdb

from . import table_docs
from .snapshot import open_readonly

GROUP_PREFIX = {
    "intelligence_platform": "ip",
    "biome": "biome",
    "biome_system": "biome_sys",
    "knowledge": "kc",
    "coreduet_system": "coreduet",
    "suggestions": "sugg",
    "portrait": "portrait",
    "siri": "siri",
    "screentime": "screentime",
    "screentime_agent": "screentime_agent",
    "photos": "photos",
    "contacts": "contacts",
    "calendar": "calendar",
}

_FTS_SHADOW = re.compile(r"(_fts\w*_(data|idx|docsize|config|content)|FTS_(data|idx|docsize|config|content))$", re.I)
_SKIP_TABLES = {"sqlite_sequence", "sqlite_stat1", "sqlite_stat4", "grdb_migrations"}


def schema_name(group: str, relpath: str) -> str:
    stem = re.sub(r"\.(db|sqlite3?|sqlitedb|sql)$", "", relpath, flags=re.I)
    stem = re.sub(r"[^A-Za-z0-9]+", "_", stem).strip("_").lower()
    return f"{GROUP_PREFIX.get(group, group)}_{stem}"[:120]


def table_name(name: str) -> str:
    return re.sub(r"[^A-Za-z0-9_]+", "_", name)


def arrow_batch(cols: list[str], batch: list) -> object | None:
    """Column-wise Arrow table for a fast bulk insert; None if types don't infer."""
    try:
        import pyarrow as pa
    except ImportError:
        return None
    try:
        names = [f"c{i}" for i in range(len(cols))]  # positional; avoids duplicate/odd names
        return pa.table({n: pa.array([r[i] for r in batch]) for i, n in enumerate(names)})
    except (pa.ArrowException, TypeError, ValueError, OverflowError):
        return None


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def _infer(values: Iterable) -> str:
    kinds = set()
    big = False
    for v in values:
        if v is None:
            continue
        if isinstance(v, bool) or isinstance(v, int):
            kinds.add("int")
            if not -(2**63) <= v < 2**63:
                big = True
        elif isinstance(v, float):
            kinds.add("float")
        elif isinstance(v, (bytes, bytearray, memoryview)):
            kinds.add("blob")
        else:
            kinds.add("text")
    if not kinds:
        return "VARCHAR"
    if kinds == {"int"}:
        return "HUGEINT" if big else "BIGINT"
    if kinds <= {"int", "float"}:
        return "DOUBLE"
    if kinds == {"blob"}:
        return "BLOB"
    return "VARCHAR"


def _coerce(v, typ: str):
    if v is None:
        return None
    if typ == "VARCHAR":
        if isinstance(v, (bytes, bytearray, memoryview)):
            return bytes(v).hex()
        return v if isinstance(v, str) else str(v)
    if typ == "BLOB" and isinstance(v, memoryview):
        return bytes(v)
    return v


@dataclass
class MirrorResult:
    schema: str
    table: str
    rows: int
    skipped: str = ""


def mirror_db(con: duckdb.DuckDBPyConnection, snapshot: str, group: str, relpath: str, db: Path,
              max_rows: int = 500_000, batch: int = 5000) -> list[MirrorResult]:
    schema = schema_name(group, relpath)
    con.execute(f"CREATE SCHEMA IF NOT EXISTS {_qi(schema)}")
    results: list[MirrorResult] = []
    src = open_readonly(db)
    src.row_factory = None
    try:
        names = [r[0] for r in src.execute(
            "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
        for name in names:
            if name in _SKIP_TABLES or _FTS_SHADOW.search(name):
                continue
            tname = table_name(name)
            try:
                n = src.execute(f"SELECT count(*) FROM {_qi(name)}").fetchone()[0]
            except sqlite3.DatabaseError as e:  # virtual tables without their module
                results.append(MirrorResult(schema, tname, 0, f"unreadable: {e}"))
                continue
            if n > max_rows:
                results.append(MirrorResult(schema, tname, n, f"over max_rows ({max_rows})"))
                continue
            cur = src.execute(f"SELECT * FROM {_qi(name)}")
            cols = [d[0] for d in cur.description]
            rows = cur.fetchall()
            types = [_infer(r[i] for r in rows) for i in range(len(cols))]
            _ensure_table(con, schema, tname, cols, types)
            full = f"{_qi(schema)}.{_qi(tname)}"
            con.execute(f"DELETE FROM {full} WHERE snapshot = ?", [snapshot])
            existing = dict(con.execute(
                "SELECT column_name, data_type FROM information_schema.columns WHERE table_schema=? AND table_name=?",
                [schema, tname]).fetchall())
            col_types = [existing.get(table_name(c), t) for c, t in zip(cols, types)]
            col_sql = ", ".join(["snapshot"] + [_qi(table_name(c)) for c in cols])
            ph = ", ".join(["?"] * (len(cols) + 1))
            try:
                for i in range(0, len(rows), batch):
                    chunk = [[snapshot] + [_coerce(v, t) for v, t in zip(r, col_types)] for r in rows[i:i + batch]]
                    arrow = arrow_batch(["snapshot"] + [table_name(c) for c in cols], chunk)
                    if arrow is not None:
                        con.register("_applekg_mirror", arrow)
                        try:
                            con.execute(f"INSERT INTO {full} ({col_sql}) SELECT * FROM _applekg_mirror")
                        finally:
                            con.unregister("_applekg_mirror")
                    else:
                        con.executemany(f"INSERT INTO {full} ({col_sql}) VALUES ({ph})", chunk)
            except duckdb.Error as e:  # type drift against an earlier snapshot's table
                con.execute(f"DELETE FROM {full} WHERE snapshot = ?", [snapshot])
                results.append(MirrorResult(schema, tname, 0, f"insert failed: {type(e).__name__}"))
                continue
            results.append(MirrorResult(schema, tname, len(rows)))
    finally:
        src.close()
    return results


def _ensure_table(con, schema: str, tname: str, cols: list[str], types: list[str]) -> None:
    full = f"{_qi(schema)}.{_qi(tname)}"
    defs = ", ".join(["snapshot VARCHAR"] + [f"{_qi(table_name(c))} {t}" for c, t in zip(cols, types)])
    con.execute(f"CREATE TABLE IF NOT EXISTS {full} ({defs})")
    have = {r[0] for r in con.execute(
        "SELECT column_name FROM information_schema.columns WHERE table_schema=? AND table_name=?",
        [schema, tname]).fetchall()}
    for c, t in zip(cols, types):
        if table_name(c) not in have:
            con.execute(f"ALTER TABLE {full} ADD COLUMN {_qi(table_name(c))} {t}")
    table_docs.comment_on(con, schema, tname)
