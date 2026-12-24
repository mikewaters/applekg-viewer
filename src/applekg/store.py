"""Load snapshots into one DuckDB file, the master store: data/applekg.duckdb.

The schema is ``schema.sql`` next to this file (``applekg schema`` prints it).
Each ``ingest_*`` step deletes the snapshot's earlier rows first, so
re-ingesting is safe. Ingest prints and returns row counts only.

Steps, in order:
    catalog      snapshot, source_file
    graph        kg_label, kg_fact            (graph.db + ontology.db)
    streams      biome_record                 (every SEGB file in any group)
    sets         biome_set_item, biome_set_state  (every Biome Set.db)
    interactions interaction, interaction_contact (interactionC.db)
    knowledge    kc_event                     (knowledgeC.db)
    photos       photo_person/face/asset/moment (Photos.sqlite)
    contacts     contact                      (every AddressBook-v22.abcddb)
    calendar     calendar_event, calendar_occurrence (Calendar.sqlitedb)
    mirror       <schema>.<table> + mirror_table (every other SQLite db)
    search       search_doc + full-text index (applekg.search)
"""

from __future__ import annotations

import json
import time
from collections.abc import Callable, Iterable, Iterator
from datetime import datetime, timezone
from importlib import resources
from pathlib import Path

import duckdb

from . import biome_sets, codec, mirror, protobuf, search, segb, table_docs
from .graph import KnowledgeGraph, entity_ref
from .calendars import CalendarStore
from .contacts import AddressBook
from .interactions import DIRECTION, InteractionStore
from .inventory import classify
from .knowledge import KnowledgeStore
from .photos import PhotosLibrary
from .snapshot import DATA_DIR, Snapshot, SnapshotFile, is_sqlite, working_copy

DEFAULT_DB = DATA_DIR / "applekg.duckdb"
TYPED_SQLITE = ("graph.db", "Set.db", "interactionC.db", "knowledgeC.db", "Photos.sqlite")
STEPS = ("catalog", "graph", "streams", "sets", "interactions", "knowledge", "photos", "contacts", "calendar",
         "mirror", "search")


def schema_sql() -> str:
    return resources.files("applekg").joinpath("schema.sql").read_text()


def connect(path: Path = DEFAULT_DB, read_only: bool = False) -> duckdb.DuckDBPyConnection:
    if read_only:
        return duckdb.connect(str(path), read_only=True)
    path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(path))
    _migrate(con)
    table_docs.apply(con, "main")
    return con


def comment(path: Path = DEFAULT_DB) -> int:
    """Write table descriptions into an existing store. Returns how many.

    Unlike ``connect`` this never migrates, so it cannot drop tables."""
    if not path.exists():
        raise FileNotFoundError(path)
    con = duckdb.connect(str(path))
    try:
        return table_docs.apply(con)
    finally:
        con.close()


def _migrate(con) -> None:
    """The store is derived data: when schema.sql changes, drop the typed tables
    and recreate them (re-run ingest to refill). Mirrored schemas are kept."""
    import hashlib
    import re

    ddl = schema_sql()
    version = hashlib.sha256(ddl.encode()).hexdigest()[:16]
    con.execute("CREATE TABLE IF NOT EXISTS applekg_meta (key VARCHAR, value VARCHAR)")
    row = con.execute("SELECT value FROM applekg_meta WHERE key = 'schema_version'").fetchone()
    if row and row[0] == version:
        return
    # unknown or older version: rebuild the typed tables
    for name in re.findall(r"CREATE OR REPLACE VIEW (\w+)", ddl):
        con.execute(f"DROP VIEW IF EXISTS {name}")
    for name in re.findall(r"CREATE TABLE IF NOT EXISTS (\w+)", ddl):
        con.execute(f"DROP TABLE IF EXISTS {name}")
    con.execute(ddl)
    con.execute("DELETE FROM applekg_meta WHERE key = 'schema_version'")
    con.execute("INSERT INTO applekg_meta VALUES ('schema_version', ?)", [version])


def _batched(rows: Iterable, n: int = 5000) -> Iterator[list]:
    batch: list = []
    for r in rows:
        batch.append(r)
        if len(batch) >= n:
            yield batch
            batch = []
    if batch:
        yield batch


def _insert(con, table: str, rows: Iterable[tuple], n: int = 20000) -> int:
    """Bulk insert via Arrow (fast); row-wise executemany as a fallback."""
    total = 0
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    for batch in _batched(rows, n):
        arrow = mirror.arrow_batch(cols, batch)
        if arrow is not None:
            con.register("_applekg_batch", arrow)
            try:
                con.execute(f"INSERT INTO {table} SELECT * FROM _applekg_batch")
            finally:
                con.unregister("_applekg_batch")
        else:
            ph = ",".join(["?"] * len(batch[0]))
            con.executemany(f"INSERT INTO {table} VALUES ({ph})", batch)
        total += len(batch)
    return total


def _clear(con, snapshot: Snapshot, *tables: str) -> None:
    for t in tables:
        con.execute(f"DELETE FROM {t} WHERE snapshot = ?", [snapshot.name])


def _j(v) -> str | None:
    return None if v is None else json.dumps(v, default=str)


def _int64(v) -> int | None:
    try:
        i = int(v)
    except (TypeError, ValueError):
        return None
    return i if -(2**63) <= i < 2**63 else None


def _files(snapshot: Snapshot, name: str | None = None) -> list[SnapshotFile]:
    return [f for f in snapshot.files() if f.path.exists() and (name is None or f.path.name == name)]


def _rel(snapshot: Snapshot, f: SnapshotFile) -> str:
    return f"{f.group}/{f.relpath}"


# ------------------------------------------------------------------ steps --

def ingest_catalog(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "snapshot", "source_file")
    meta = {}
    mf = snapshot.root / "snapshot.txt"
    if mf.exists():
        for line in mf.read_text().splitlines():
            k, _, v = line.partition("=")
            meta[k] = v
    con.execute("INSERT INTO snapshot VALUES (?,?,?,?,?,?)",
                [snapshot.name, meta.get("created_utc"), meta.get("host_os"), meta.get("hardware"),
                 meta.get("groups"), datetime.now(timezone.utc)])
    rows = ((snapshot.name, f.group, f.relpath, f.bytes,
             datetime.fromtimestamp(f.mtime_epoch, timezone.utc) if f.mtime_epoch else None, classify(f.path))
            for f in _files(snapshot))
    return _insert(con, "source_file", rows)


def ingest_graph(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "kg_fact", "kg_label")
    total = 0
    for f in _files(snapshot, "graph.db"):
        onto = f.path.with_name("ontology.db")
        g_path = working_copy(f.path, snapshot)
        o_path = working_copy(onto, snapshot) if onto.exists() else None
        with KnowledgeGraph(g_path, o_path) as kg:
            labels = [(snapshot.name, k, "predicate", v) for k, v in kg.predicate_labels.items()]
            labels += [(snapshot.name, k, "class", v) for k, v in kg.class_labels.items()]
            _insert(con, "kg_label", labels)
            for table in kg.fact_tables():
                rows = ((snapshot.name, table, _int64(x.subject), x.predicate, kg.label(x.predicate),
                         None if x.object is None else str(x.object), entity_ref(x.object),
                         _int64(x.relationship_id) or 0, x.relationship_predicate or None, x.confidence,
                         _int64(x.sources), x.source_key, x.timestamp)
                        for x in kg.facts(table))
                total += _insert(con, "kg_fact", rows)
    return total


def ingest_streams(con, snapshot: Snapshot, keep_payload: bool = True) -> int:
    _clear(con, snapshot, "biome_record")

    def rows() -> Iterator[tuple]:
        for f in _files(snapshot):
            if f.path.name.endswith(("-wal", "-shm")) or segb.segb_version(f.path) is None:
                continue
            try:
                for r in segb.read_file(f.path):
                    fields = r.decoded() if r.data else None
                    loc = r.location
                    yield (snapshot.name, f.group, loc.stream, loc.visibility, loc.origin, loc.device,
                           _rel(snapshot, f), r.offset, r.segb_version, r.state, r.timestamp, r.timestamp2,
                           r.crc_ok, r.data if keep_payload else None,
                           _j(protobuf.to_dict(fields)) if fields is not None else None)
            except Exception:  # noqa: BLE001 - damaged segment; the inventory reports these
                continue

    return _insert(con, "biome_record", rows(), 2000)


def ingest_sets(con, snapshot: Snapshot, keep_payload: bool = False) -> int:
    _clear(con, snapshot, "biome_set_item", "biome_set_state")
    total = 0
    for f in _files(snapshot, "Set.db"):
        loc = biome_sets.locate_set(f.path)
        wc = working_copy(f.path, snapshot)
        rel = _rel(snapshot, f)
        state = [(snapshot.name, f.group, loc.key, rel, k,
                  v.hex() if isinstance(v, (bytes, memoryview)) else None if v is None else str(v))
                 for k, v in biome_sets.read_keyvalue(wc).items()]
        _insert(con, "biome_set_state", state)

        def rows() -> Iterator[tuple]:
            for it in biome_sets.read_set(wc, loc):
                container = codec.unwrap(it.content)[0] if it.content else None
                yield (snapshot.name, f.group, loc.key, loc.set_name, loc.associated_set, loc.source_identifier,
                       rel, _int64(it.instance_hash), _int64(it.source_item_id_hash), _int64(it.content_hash),
                       it.device_row_id, it.sequence_number, it.written_at, it.deleted_at, container,
                       it.content if keep_payload else None, _j(codec.decode_blob(it.content)),
                       _j(codec.decode_blob(it.metacontent)),
                       _j({k: codec.jsonable(v) for k, v in it.fields.items()}) if it.fields else None)

        total += _insert(con, "biome_set_item", rows(), 2000)
    return total


def ingest_interactions(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "interaction", "interaction_contact")
    total = 0
    for f in _files(snapshot, "interactionC.db"):
        rel = _rel(snapshot, f)
        with InteractionStore(working_copy(f.path, snapshot)) as s:
            _insert(con, "interaction_contact", (
                (snapshot.name, f.group, rel, c.pk, c.identifier, c.custom_identifier, c.display_name, c.person_id,
                 c.person_id_type, c.type, c.display_type, c.incoming_sender_count, c.incoming_recipient_count,
                 c.outgoing_recipient_count, c.created, c.first_incoming_sender, c.first_incoming_recipient,
                 c.first_outgoing_recipient, c.last_incoming_sender, c.last_incoming_recipient,
                 c.last_outgoing_recipient) for c in s.contacts()))
            total += _insert(con, "interaction", (
                (snapshot.name, f.group, rel, i.pk, i.uuid, i.bundle_id, i.target_bundle_id, i.direction,
                 DIRECTION.get(i.direction), i.mechanism, i.is_response, i.start, i.end, i.created, i.updated,
                 i.account, i.domain_identifier, i.derived_intent_identifier, i.group_name, i.content_url,
                 i.location_uuid, i.sender_pk, i.recipient_count, i.recipient_pks, i.keywords)
                for i in s.interactions()))
    return total


def ingest_knowledge(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "kc_event")
    total = 0
    for f in _files(snapshot, "knowledgeC.db"):
        rel = _rel(snapshot, f)
        with KnowledgeStore(working_copy(f.path, snapshot)) as s:
            total += _insert(con, "kc_event", (
                (snapshot.name, f.group, rel, e.pk, e.stream, e.start, e.end, e.created, e.seconds_from_gmt,
                 e.value_string, e.value_integer, e.value_double, e.value_type, e.confidence, e.uuid, e.bundle_id,
                 _j(codec.jsonable(e.source)), _j(codec.jsonable(e.metadata)))
                for e in s.events()))
    return total


def ingest_photos(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "photo_person", "photo_face", "photo_asset", "photo_moment")
    total = 0
    for f in _files(snapshot, "Photos.sqlite"):
        with PhotosLibrary(working_copy(f.path, snapshot)) as p:
            s = snapshot.name
            total += _insert(con, "photo_person", (
                (s, x.pk, x.uuid, x.display_name, x.full_name, x.face_count, x.type, x.verified_type,
                 x.detection_type, x.age_type, x.gender_type, x.merge_target_pk, x.md_id, x.person_uri,
                 x.is_me_confidence, _j(x.contact_matching)) for x in p.persons()))
            total += _insert(con, "photo_face", (
                (s, x.pk, x.uuid, x.person_pk, x.asset_pk, x.age_type, x.gender_type, x.quality, x.manual, x.hidden)
                for x in p.faces()))
            total += _insert(con, "photo_asset", (
                (s, x.pk, x.uuid, x.created, x.added, x.latitude, x.longitude, x.kind, x.favorite, x.hidden,
                 x.trashed, x.moment_pk, x.filename) for x in p.assets()))
            total += _insert(con, "photo_moment", (
                (s, x.pk, x.uuid, x.start, x.end, x.title, x.subtitle, x.latitude, x.longitude, x.asset_count)
                for x in p.moments()))
    return total


def ingest_contacts(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "contact")
    total = 0
    for f in _files(snapshot, "AddressBook-v22.abcddb"):
        rel = _rel(snapshot, f)
        with AddressBook(working_copy(f.path, snapshot)) as ab:
            total += _insert(con, "contact", (
                (snapshot.name, f.group, rel, c.pk, c.uid, c.kind, c.display_name, c.first_name, c.middle_name,
                 c.last_name, c.nickname, c.organization, c.department, c.job_title, c.birthday, c.created,
                 c.modified, c.is_me, [e["value"] for e in c.emails], [p["value"] for p in c.phones], c.groups,
                 _j({"emails": c.emails, "phones": c.phones, "addresses": c.addresses, "urls": c.urls,
                     "related": c.related, "social": c.social}))
                for c in ab.contacts()))
    return total


def ingest_calendar(con, snapshot: Snapshot) -> int:
    _clear(con, snapshot, "calendar_event", "calendar_occurrence")
    total = 0
    for f in _files(snapshot, "Calendar.sqlitedb"):
        with CalendarStore(working_copy(f.path, snapshot)) as cs:
            total += _insert(con, "calendar_event", (
                (snapshot.name, f.group, e.pk, e.uuid, e.kind, e.entity_type, e.summary, e.description, e.start,
                 e.end, e.start_tz, e.all_day, e.calendar, e.store, e.location, e.location_address, e.latitude,
                 e.longitude, e.status, e.availability, e.has_recurrences, e.url, e.conference_url, e.organizer,
                 e.created, e.modified, e.due, e.completed, len(e.attendees), _j(e.attendees))
                for e in cs.events()))
            total += _insert(con, "calendar_occurrence", (
                (snapshot.name, o.event_pk, o.start, o.end) for o in cs.occurrences()))
    return total


def ingest_mirror(con, snapshot: Snapshot, max_rows: int = 500_000) -> int:
    _clear(con, snapshot, "mirror_table")
    total = 0
    for f in _files(snapshot):
        if f.path.name in TYPED_SQLITE or "-fullRebuild" in f.path.name or not is_sqlite(f.path):
            continue
        try:
            results = mirror.mirror_db(con, snapshot.name, f.group, f.relpath, working_copy(f.path, snapshot),
                                       max_rows=max_rows)
        except Exception as e:  # noqa: BLE001 - unreadable/encrypted db
            results = [mirror.MirrorResult(mirror.schema_name(f.group, f.relpath), "", 0, f"error: {type(e).__name__}")]
        for r in results:
            con.execute("INSERT INTO mirror_table VALUES (?,?,?,?,?,?,?)",
                        [snapshot.name, f.group, f.relpath, r.schema, r.table, r.rows, r.skipped or None])
            total += r.rows
    return total


def ingest_search(con, snapshot: Snapshot) -> int:
    """Search documents from the typed tables above, then the full-text index."""
    n = search.build_docs(con, snapshot.name)
    search.build_index(con)
    return n


STEP_FUNCS: dict[str, Callable] = {
    "catalog": ingest_catalog, "graph": ingest_graph, "streams": ingest_streams, "sets": ingest_sets,
    "interactions": ingest_interactions, "knowledge": ingest_knowledge, "photos": ingest_photos,
    "contacts": ingest_contacts, "calendar": ingest_calendar, "mirror": ingest_mirror, "search": ingest_search,
}


def prune_snapshots(keep: Iterable[str], db_path: Path = DEFAULT_DB) -> int:
    """Delete rows of every snapshot not in ``keep`` from the typed tables.

    The store is derived data, so this removes nothing that a sync and ingest
    cannot rebuild. Returns the number of rows removed."""
    keep = list(keep)
    con = connect(db_path)
    removed = 0
    try:
        tables = [r[0] for r in con.execute("""
            SELECT c.table_name FROM information_schema.columns c
            JOIN information_schema.tables t USING (table_schema, table_name)
            WHERE c.table_schema = 'main' AND c.column_name = 'snapshot' AND t.table_type = 'BASE TABLE'""").fetchall()]
        marks = ",".join("?" * len(keep)) or "NULL"
        for t in tables:
            n = con.execute(f"SELECT count(*) FROM {t} WHERE snapshot NOT IN ({marks})", keep).fetchone()[0]
            if n:
                con.execute(f"DELETE FROM {t} WHERE snapshot NOT IN ({marks})", keep)
                removed += n
        if removed:
            search.build_index(con)
        return removed
    finally:
        con.close()


def ingest(snapshot: Snapshot, db_path: Path = DEFAULT_DB, steps: Iterable[str] = STEPS,
           progress: Callable[[str], None] | None = None) -> dict[str, int]:
    """Run ingest steps for one snapshot. Returns {step: rows}."""
    con = connect(db_path)
    counts: dict[str, int] = {}
    try:
        for step in steps:
            t0 = time.monotonic()
            counts[step] = STEP_FUNCS[step](con, snapshot)
            if progress:
                progress(f"{snapshot.name} {step}: {counts[step]} rows in {time.monotonic() - t0:.1f}s")
        return counts
    finally:
        con.close()
