"""Synthetic fixtures that mimic Apple's formats. No real data."""

from __future__ import annotations

import sqlite3
import struct
import zlib
from pathlib import Path

import pytest


# -- protobuf encoding (just enough to build payloads) ------------------------
def varint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        out.append(b | (0x80 if n else 0))
        if not n:
            return bytes(out)


def pb_varint(field: int, n: int) -> bytes:
    return varint(field << 3) + varint(n)


def pb_bytes(field: int, data: bytes) -> bytes:
    return varint(field << 3 | 2) + varint(len(data)) + data


def pb_double(field: int, d: float) -> bytes:
    return varint(field << 3 | 1) + struct.pack("<d", d)


# -- SEGB writers ---------------------------------------------------------------
def write_segb2(path: Path, records: list[tuple[int, float, bytes]], created: float = 7.0e8) -> None:
    """records: (state, cocoa_ts, payload). Layout mirrors ccl_segb2's reader."""
    header_len = 32
    body = bytearray()
    trailer = bytearray()
    for state, ts, data in records:
        entry = struct.pack("<Ii", zlib.crc32(data), 0) + data
        body += entry
        end_offset = len(body)  # relative to the entry area
        trailer += struct.pack("<2id", end_offset, state, ts)
        if end_offset % 4:
            body += b"\x00" * (4 - end_offset % 4)
    header = struct.pack("<4sid16s", b"SEGB", len(records), created, b"\x00" * 16)
    assert len(header) == header_len
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(body) + bytes(trailer))


def write_segb1(path: Path, records: list[tuple[int, float, float, bytes]]) -> None:
    body = bytearray()
    for state, ts1, ts2, data in records:
        body += struct.pack("<iiddIi", len(data), state, ts1, ts2, zlib.crc32(data), 0) + data
        if (56 + len(body)) % 8:
            body += b"\x00" * (8 - (56 + len(body)) % 8)
    end = 56 + len(body)
    header = struct.pack("<I", end) + b"\x00" * 48 + b"SEGB"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(header + bytes(body))


# -- graph.db / ontology.db -----------------------------------------------------
GRAPH_COLS = "subject INTEGER, predicate TEXT, relationshipId INTEGER, relationshipPredicate TEXT, object, confidence REAL, sources TEXT, sourceDuplicates TEXT, timestamp REAL"


def write_graph(path: Path, wal: bool = False) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(path)
    if wal:
        con.execute("PRAGMA journal_mode=wal")
    for t in ("stable_graph", "event_graph", "expired_stable_graph", "expired_event_graph"):
        con.execute(f"CREATE TABLE {t} ({GRAPH_COLS})")
    con.execute("CREATE TABLE entity (id INTEGER PRIMARY KEY)")
    rows = [
        (1, "PS1", None, None, "SB104", 1.0, None, None, 7.0e8),
        (1, "PS33", None, None, "Alex Example", 1.0, None, None, 7.0e8),
        (1, "nm_isCurrentUser", None, None, "true", 1.0, None, None, 7.0e8),
        (2, "PS1", None, None, "SB104", 1.0, None, None, 7.0e8),
        (2, "PS33", None, None, "Sam Sample", 1.0, None, None, 7.0e8),
        (3, "PS1", None, None, "SB10", 1.0, None, None, 7.0e8),
        (3, "PS33", None, None, "Example Corp", 1.0, None, None, 7.0e8),
        (2, "PS500", 44, "PS1", "CS165", 0.9, None, None, 7.0e8),
        (2, "PS500", 44, "PS45", "md:3", 0.9, None, None, 7.0e8),
    ]
    con.executemany("INSERT INTO stable_graph VALUES (?,?,?,?,?,?,?,?,?)", rows)
    con.execute("INSERT INTO event_graph VALUES (9, 'PS33', NULL, NULL, 'Team lunch', 1.0, NULL, NULL, 7.1e8)")
    con.commit()
    if not wal:
        con.close()
    else:
        # leave the WAL un-checkpointed, like a live Apple store
        con.execute("PRAGMA wal_autocheckpoint=0")
        con.execute("INSERT INTO stable_graph VALUES (2, 'PS37', NULL, NULL, '1990-01-01', 0.5, NULL, NULL, 7.0e8)")
        con.commit()
        return con  # type: ignore[return-value]


def write_ontology(path: Path) -> None:
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE class (id TEXT, label TEXT, intValue INTEGER)")
    con.execute("CREATE TABLE predicate (id TEXT, label TEXT, intValue INTEGER)")
    con.executemany("INSERT INTO class VALUES (?,?,?)", [("SB104", "person", 104), ("SB10", "organization", 10)])
    con.executemany(
        "INSERT INTO predicate VALUES (?,?,?)",
        [("PS1", "type", 1), ("PS33", "name", 33), ("PS500", "employer", 500), ("PS45", "member of", 45)],
    )
    con.commit()
    con.close()


@pytest.fixture
def snapshot_dir(tmp_path: Path) -> Path:
    """A snapshot laid out exactly as tools/sync-apple-stores.sh writes one."""
    root = tmp_path / "snapshots" / "20260101T000000Z"
    ip = root / "intelligence_platform"
    write_graph(ip / "graph.db")
    write_ontology(ip / "ontology.db")
    payload = pb_bytes(1, b"com.apple.Safari") + pb_varint(2, 1) + pb_double(3, 7.0e8) + pb_bytes(
        4, pb_bytes(1, b"nested text here")
    )
    write_segb2(
        root / "biome/streams/restricted/App.InFocus/local/100",
        [(1, 7.0e8, payload), (1, 7.0e8 + 60, payload), (3, 7.0e8 + 120, payload)],
    )
    write_segb1(root / "biome/streams/public/Old.Stream/local/1", [(1, 6.0e8, 6.0e8 + 1, payload)])
    (root / "biome/sync").mkdir(parents=True)
    sqlite3.connect(root / "biome/sync/sync.db").execute("CREATE TABLE DevicePeer (name TEXT, me INTEGER)").connection.close()
    write_portrait_stream(root / "portrait/streams/rankedSocialHighlights/local/5", payload)
    write_set_db(root / "biome/sets/Default/App.Intents.IndexedEntity/sourceIdentifier=com.apple.Notes/Database/Set.db",
                 compressed=True)
    write_set_db(root / "biome/sets/Default/App.InstalledApp/Database/Set.db", compressed=False)
    write_interactions(root / "coreduet_system/People/interactionC.db")
    write_knowledge(root / "knowledge/knowledgeC.db")
    write_photos(root / "photos/Photos Library.photoslibrary/Photos.sqlite")
    write_artifact(root / "intelligence_platform/Artifacts/siri/remembers/view.db")
    write_addressbook(root / "contacts/Sources/SRC-1/AddressBook-v22.abcddb")
    write_calendar(root / "calendar/Calendar.sqlitedb")
    lines = ["group\trelpath\tbytes\tmtime_epoch\tstatus\tsource"]
    for p in sorted(root.rglob("*")):
        if p.is_file():
            rel = p.relative_to(root)
            lines.append(f"{rel.parts[0]}\t{Path(*rel.parts[1:])}\t{p.stat().st_size}\t0\tcopied\t/fake/{rel}")
    (root / "manifest.tsv").write_text("\n".join(lines) + "\n")
    (root / "snapshot.txt").write_text("created_utc=20260101T000000Z\nhost_os=27.2.1 (test)\nuser_home=/Users/x\n")
    return root


from tests.fixtures_readers import (  # noqa: E402  (needs the helpers above)
    write_addressbook,
    write_calendar,
    write_artifact,
    write_interactions,
    write_knowledge,
    write_photos,
    write_portrait_stream,
    write_set_db,
)
