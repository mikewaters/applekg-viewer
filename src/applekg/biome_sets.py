"""Read Biome *Sets*: SQLite-backed collections under ``Biome/sets``.

Layout (macOS 26/27, not covered by the reference projects):

    Biome/sets/<Collection>/<SetName>[/associatedSet=<Set>][/sourceIdentifier=<bundle>]/Database/Set.db

``<Collection>`` is ``Default`` on this Mac. Each ``Set.db`` holds one set's
items with CRDT-style provenance, ready for cross-device sync:

    content(content_hash, content)                 the item body: version byte
                                                   + LZFSE-compressed protobuf
    metacontent(instance_hash, metacontent)        per-instance metadata (protobuf)
    metacontent_field(instance_hash, F…)           indexed metadata fields, columns
                                                   named by hex field id
    metacontent_provenance(device_row_id, source_item_id_hash, instance_hash,
        content_hash, sequence_number, deleted_run_length, written_date,
        deleted_date)                              one row per item instance;
                                                   dates are Unix microseconds
    content_provenance(...)                        same for content rows
    device(device_row_id, device_uuid, ...)        writer devices
    keyvalue(key, string_value, integer_value, data_value)
                                                   set state (lastDeltaDate, ...)

An *item* is a metacontent_provenance row joined to its metacontent, content
and indexed fields.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import codec, protobuf
from .snapshot import open_readonly


@dataclass(frozen=True)
class SetLocation:
    collection: str  # Default
    set_name: str  # e.g. App.Intents.IndexedEntity
    associated_set: str  # e.g. Mail.ImportedAttachment, or ''
    source_identifier: str  # e.g. com.apple.mail, or ''

    @property
    def key(self) -> str:
        k = self.set_name
        if self.associated_set:
            k += f"[{self.associated_set}]"
        if self.source_identifier:
            k += f"@{self.source_identifier}"
        return k


@dataclass
class SetItem:
    location: SetLocation
    instance_hash: int
    source_item_id_hash: int | None
    content_hash: int | None
    device_row_id: int | None
    sequence_number: int | None
    written_at: datetime | None
    deleted_at: datetime | None
    content: bytes | None
    metacontent: bytes | None
    fields: dict[str, Any] = field(default_factory=dict)  # metacontent_field columns

    @property
    def deleted(self) -> bool:
        return self.deleted_at is not None or (self.content is None and self.content_hash is not None)

    def content_fields(self) -> list[protobuf.Field] | None:
        if not self.content:
            return None
        return codec.decode_payload(self.content)[1]

    def metacontent_fields(self) -> list[protobuf.Field] | None:
        if not self.metacontent:
            return None
        return codec.decode_payload(self.metacontent)[1]


def locate_set(path: Path) -> SetLocation:
    parts = Path(path).parts
    if "sets" not in parts:
        return SetLocation("", Path(path).parent.parent.name, "", "")
    i = len(parts) - 1 - parts[::-1].index("sets")
    rest = list(parts[i + 1 :])
    if rest and rest[-1] == "Set.db":
        rest = rest[:-1]
    if rest and rest[-1] == "Database":
        rest = rest[:-1]
    collection = rest[0] if rest else ""
    name = rest[1] if len(rest) > 1 else ""
    assoc = src = ""
    for comp in rest[2:]:
        k, _, v = comp.partition("=")
        if k == "associatedSet":
            assoc = v
        elif k == "sourceIdentifier":
            src = v
    return SetLocation(collection, name, assoc, src)


def iter_set_dbs(biome_root: Path) -> Iterator[Path]:
    """Every Set.db under a Biome folder."""
    sets = biome_root / "sets"
    if sets.exists():
        yield from sorted(sets.rglob("Database/Set.db"))


def _tables(con) -> set[str]:
    return {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type='table'")}


def read_keyvalue(db: Path) -> dict[str, Any]:
    con = open_readonly(db)
    try:
        if "keyvalue" not in _tables(con):
            return {}
        out = {}
        for k, s, i, d in con.execute("SELECT key, string_value, integer_value, data_value FROM keyvalue"):
            out[k] = s if s is not None else i if i is not None else d
        return out
    finally:
        con.close()


def read_set(db: Path, location: SetLocation | None = None, include_deleted: bool = True) -> Iterator[SetItem]:
    """Items of one Set.db (a working copy; see snapshot.working_copy)."""
    loc = location or locate_set(db)
    con = open_readonly(db)
    try:
        tables = _tables(con)
        if "metacontent_provenance" not in tables:
            return
        field_cols: list[str] = []
        join_fields = ""
        if "metacontent_field" in tables:
            field_cols = [r[1] for r in con.execute("PRAGMA table_info(metacontent_field)") if r[1] != "instance_hash"]
            join_fields = "LEFT JOIN metacontent_field f ON f.instance_hash = p.instance_hash"
        sel_fields = "".join(f', f."{c}"' for c in field_cols)
        where = "" if include_deleted else "WHERE p.deleted_date IS NULL"
        sql = f"""
            SELECT p.instance_hash, p.source_item_id_hash, p.content_hash, p.device_row_id,
                   p.sequence_number, p.written_date, p.deleted_date,
                   c.content, m.metacontent{sel_fields}
            FROM metacontent_provenance p
            LEFT JOIN metacontent m ON m.instance_hash = p.instance_hash
            LEFT JOIN content c ON c.content_hash = p.content_hash
            {join_fields}
            {where}
            ORDER BY p.sequence_number
        """
        for row in con.execute(sql):
            row = tuple(row)
            fields = {c: v for c, v in zip(field_cols, row[9:]) if v is not None}
            yield SetItem(
                location=loc,
                instance_hash=row[0], source_item_id_hash=row[1], content_hash=row[2],
                device_row_id=row[3], sequence_number=row[4],
                written_at=codec.unix_us(row[5]), deleted_at=codec.unix_us(row[6]),
                content=row[7], metacontent=row[8], fields=fields,
            )
    finally:
        con.close()
