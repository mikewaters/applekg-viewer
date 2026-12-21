"""knowledgeC.db (CoreDuet Knowledge): the older event log Biome replaces.

``~/Library/Application Support/Knowledge/knowledgeC.db`` (user) and
``/private/var/db/CoreDuet/Knowledge/knowledgeC.db`` (system).

    ZOBJECT                 events (rows with ZSTREAMNAME): stream, start/end,
                            a typed value (string / integer / double), source,
                            structured metadata
    ZSOURCE                 bundle id, device, group / item / intent ids
    ZSTRUCTUREDMETADATA     one wide row (~240 columns) per event; the column
                            name says which metadata key it holds
    ZCUSTOMMETADATA         name/value pairs linked through Z_<n>EVENT
    ZSYNCPEER               devices this store syncs with
"""

from __future__ import annotations

import re
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import codec, coredata
from .coredata import date
from .snapshot import open_readonly


@dataclass
class KnowledgeEvent:
    pk: int
    stream: str
    start: datetime | None
    end: datetime | None
    created: datetime | None
    seconds_from_gmt: int | None
    value_string: str | None
    value_integer: int | None
    value_double: float | None
    value_type: int | None
    confidence: float | None
    uuid: str | None
    bundle_id: str | None
    source: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, Any] = field(default_factory=dict)


_META_COL = re.compile(r"^Z_?")


def metadata_key(col: str) -> str:
    """Z_DKAPPLICATIONACTIVITYMETADATAKEY__ISELIGIBLEFORPREDICTION -> _DKAPPLICATIONACTIVITYMETADATAKEY.ISELIGIBLEFORPREDICTION"""
    k = col[1:] if col.startswith("Z") else col
    return k.replace("__", ".")


def _jsonish(v: Any) -> Any:
    if isinstance(v, (bytes, bytearray, memoryview)):
        return codec.decode_blob(bytes(v))
    return v


class KnowledgeStore:
    def __init__(self, db: Path):
        self.con = open_readonly(db)
        self.tables = coredata.tables(self.con)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> KnowledgeStore:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def streams(self) -> dict[str, int]:
        if "ZOBJECT" not in self.tables:
            return {}
        return {s: n for s, n in self.con.execute(
            "SELECT ZSTREAMNAME, count(*) FROM ZOBJECT WHERE ZSTREAMNAME IS NOT NULL GROUP BY 1 ORDER BY 2 DESC")}

    def _sources(self) -> dict[int, dict[str, Any]]:
        if "ZSOURCE" not in self.tables:
            return {}
        cols = [c for c in coredata.columns(self.con, "ZSOURCE") if c not in ("Z_ENT", "Z_OPT")]
        out = {}
        for row in self.con.execute(f'SELECT {", ".join(cols)} FROM ZSOURCE'):
            d = dict(zip(cols, tuple(row)))
            out[d.pop("Z_PK")] = {metadata_key(k).lower(): v for k, v in d.items() if v is not None}
        return out

    def _structured(self) -> dict[int, dict[str, Any]]:
        if "ZSTRUCTUREDMETADATA" not in self.tables:
            return {}
        cols = [c for c in coredata.columns(self.con, "ZSTRUCTUREDMETADATA") if c not in ("Z_ENT", "Z_OPT")]
        out = {}
        for row in self.con.execute(f'SELECT {", ".join(chr(34) + c + chr(34) for c in cols)} FROM ZSTRUCTUREDMETADATA'):
            d = dict(zip(cols, tuple(row)))
            pk = d.pop("Z_PK")
            out[pk] = {metadata_key(k): _jsonish(v) for k, v in d.items() if v is not None}
        return out

    def _custom(self) -> dict[int, dict[str, Any]]:
        if "ZCUSTOMMETADATA" not in self.tables:
            return {}
        lt = coredata.link_table(self.con, "EVENT")
        if not lt:
            return {}
        name, cols = lt
        meta_col = coredata.col_ending(cols, "CUSTOMMETADATA")
        ev_col = next((c for c in cols if c != meta_col), None)
        values = {}
        for pk, n, s, i, d, t, b in self.con.execute(
                "SELECT Z_PK, ZNAME, ZSTRINGVALUE, ZINTEGERVALUE, ZDOUBLEVALUE, ZDATEVALUE, ZBINARYVALUE FROM ZCUSTOMMETADATA"):
            v = s if s is not None else i if i is not None else d if d is not None else (
                date(t).isoformat() if t else _jsonish(b))
            values[pk] = (n, v)
        out: dict[int, dict[str, Any]] = {}
        for m, e in self.con.execute(f'SELECT "{meta_col}", "{ev_col}" FROM "{name}"'):
            if m in values:
                k, v = values[m]
                out.setdefault(e, {})[k] = v
        return out

    def events(self, stream: str | None = None) -> Iterator[KnowledgeEvent]:
        if "ZOBJECT" not in self.tables:
            return
        sources, structured, custom = self._sources(), self._structured(), self._custom()
        wanted = ["Z_PK", "ZSTREAMNAME", "ZSTARTDATE", "ZENDDATE", "ZCREATIONDATE", "ZSECONDSFROMGMT",
                  "ZVALUESTRING", "ZVALUEINTEGER", "ZVALUEDOUBLE", "ZVALUETYPECODE", "ZCONFIDENCE", "ZUUID",
                  "ZSOURCE", "ZSTRUCTUREDMETADATA"]
        where = "WHERE ZSTREAMNAME IS NOT NULL"
        if stream:
            where += " AND ZSTREAMNAME = '" + stream.replace("'", "''") + "'"
        for r in coredata.select_existing(self.con, "ZOBJECT", wanted, where + " ORDER BY ZSTARTDATE"):
            src = sources.get(r["ZSOURCE"], {})
            meta = dict(structured.get(r["ZSTRUCTUREDMETADATA"], {}))
            meta.update(custom.get(r["Z_PK"], {}))
            yield KnowledgeEvent(
                r["Z_PK"], r["ZSTREAMNAME"], date(r["ZSTARTDATE"]), date(r["ZENDDATE"]), date(r["ZCREATIONDATE"]),
                r["ZSECONDSFROMGMT"], r["ZVALUESTRING"], r["ZVALUEINTEGER"], r["ZVALUEDOUBLE"],
                r["ZVALUETYPECODE"], r["ZCONFIDENCE"], r["ZUUID"], src.get("bundleid"), src, meta,
            )
