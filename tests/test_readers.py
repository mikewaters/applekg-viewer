"""Typed readers, codec, mirror and the master-schema ingest, on synthetic data."""

from __future__ import annotations

import json
from pathlib import Path

from applekg import biome_sets, codec, protobuf, segb, snapshot, store
from applekg.interactions import InteractionStore
from applekg.knowledge import KnowledgeStore
from applekg.photos import PhotosLibrary

from .conftest import pb_bytes, pb_varint


def test_codec_times_and_lzfse():
    assert codec.cocoa(0) is None
    assert codec.cocoa(7.0e8).year == 2023
    assert codec.unix_us(1_790_000_000_000_000).year == 2026
    assert codec.guess_time(1_790_000_000_000_000).year == 2026
    assert codec.guess_time(7.0e8).year == 2023
    body = pb_bytes(1, b"hello world") * 20
    blob = b"\x01" + codec.lzfse_compress(body)
    chain, inner = codec.unwrap(blob)
    assert chain == "v1+lzfse" and inner == body
    d = codec.decode_blob(blob)
    assert d["format"] == "protobuf" and d["container"] == "v1+lzfse"


def test_protobuf_to_dict_and_get():
    fs = protobuf.decode(pb_bytes(1, b"a") + pb_bytes(1, b"b") + pb_bytes(4, pb_varint(2, 7)))
    assert protobuf.to_dict(fs) == {"1": ["a", "b"], "4": {"2": 7}}
    assert protobuf.get(fs, 4, 2) == 7


def test_codec_plist_and_nskeyed():
    import plistlib

    assert codec.decode_blob(plistlib.dumps({"a": 1}, fmt=plistlib.FMT_BINARY))["value"] == {"a": 1}
    archived = {
        "$archiver": "NSKeyedArchiver", "$version": 100000, "$top": {"root": plistlib.UID(1)},
        "$objects": ["$null", {"NS.keys": [plistlib.UID(2)], "NS.objects": [plistlib.UID(3)], "$class": plistlib.UID(4)},
                     "contactIdentifier", "CN-1", {"$classname": "NSDictionary"}],
    }
    assert codec.load_plist(plistlib.dumps(archived, fmt=plistlib.FMT_BINARY)) == {"contactIdentifier": "CN-1"}


def test_stream_locate_layouts():
    assert segb.locate(Path("Biome/streams/restricted/App.InFocus/local/1")) == segb.StreamLocation(
        "App.InFocus", "restricted", "local", "")
    assert segb.locate(Path("Biome/streams/public/X/remote/DEV-1/9")).device == "DEV-1"
    loc = segb.locate(Path("PersonalizationPortrait/streams/rankedSocialHighlights/local/5"))
    assert (loc.stream, loc.visibility, loc.origin) == ("rankedSocialHighlights", "", "local")
    loc = segb.locate(Path("Biome/streams/restricted/App.InFocus/local/tombstone/7"))
    assert (loc.stream, loc.origin) == ("App.InFocus", "local/tombstone")
    loc = segb.locate(Path("Biome/streams/restricted/App.InFocus/remote/DEV-2/tombstone/7"))
    assert (loc.stream, loc.origin, loc.device) == ("App.InFocus", "remote/tombstone", "DEV-2")
    # a bare tombstone folder (no local/remote) still names the stream
    assert segb.locate(Path("Biome/streams/public/Y/tombstone/1")).stream == "Y"


def test_biome_sets(snapshot_dir):
    db = next(snapshot_dir.rglob("sourceIdentifier=com.apple.Notes/Database/Set.db"))
    loc = biome_sets.locate_set(db)
    assert (loc.set_name, loc.source_identifier, loc.key) == (
        "App.Intents.IndexedEntity", "com.apple.Notes", "App.Intents.IndexedEntity@com.apple.Notes")
    items = list(biome_sets.read_set(db))
    assert len(items) == 3
    live = [i for i in items if i.deleted_at is None]
    assert len(live) == 2
    assert protobuf.get(live[0].content_fields(), 6, 3) == "Sam Sample note"
    assert live[0].fields == {"FB9FC": "NoteEntity", "FB9FE": "ID-1"}
    assert biome_sets.read_keyvalue(db)["lastDeltaDate"] == 1790000000000000


def test_interactions(snapshot_dir):
    with InteractionStore(next(snapshot_dir.rglob("interactionC.db"))) as s:
        contacts = {c.pk: c for c in s.contacts()}
        inters = {i.pk: i for i in s.interactions()}
    assert contacts[1].display_name == "Sam Sample" and contacts[1].person_id == "CN-1"
    assert sorted(inters[10].recipient_pks) == [1, 2] and inters[10].keywords == ["lunch"]
    assert inters[11].sender_pk == 1 and inters[10].start.year == 2023


def test_knowledge(snapshot_dir):
    with KnowledgeStore(next(snapshot_dir.rglob("knowledgeC.db"))) as s:
        assert s.streams() == {"/app/usage": 1, "/display/isBacklit": 1}
        ev = next(s.events("/app/usage"))
    assert ev.bundle_id == "com.apple.Safari"
    assert ev.metadata["_DKAPPLICATIONACTIVITYMETADATAKEY.ACTIVITYTYPE"] == "com.apple.Safari.browse"
    assert ev.metadata["reason"] == "user"


def test_photos(snapshot_dir):
    with PhotosLibrary(next(snapshot_dir.rglob("Photos.sqlite"))) as p:
        people = list(p.persons())
        assets = {a.pk: a for a in p.assets()}
        assert len(list(p.faces())) == 2 and next(p.moments()).title == "London"
    assert people[0].contact_matching == {"contactIdentifier": "CN-1"}
    assert assets[2].latitude is None and assets[1].favorite is True


def test_master_ingest(snapshot_dir, tmp_path):
    snap = snapshot.Snapshot(snapshot_dir)
    db = tmp_path / "kg.duckdb"
    counts = store.ingest(snap, db)
    assert counts["graph"] == 10
    assert counts["streams"] == 5  # 3 + 1 + 1 portrait
    assert counts["sets"] == 6
    assert counts["interactions"] == 2
    assert counts["knowledge"] == 2
    assert counts["photos"] == 2 + 2 + 2 + 1
    con = store.connect(db)
    q = lambda sql: con.execute(sql).fetchall()  # noqa: E731

    # graph: entity view and reified edge with its target's name
    ents = {r[0]: r for r in q("SELECT entity, class_label, name, is_current_user FROM kg_entity")}
    assert ents[1][1:] == ("person", "Alex Example", True)
    (target,) = q("SELECT target_entity FROM kg_edge WHERE predicate = 'PS500'")[0]
    assert ents[target][2] == "Example Corp"

    # sets: decoded JSON is queryable
    (title,) = q("""SELECT content_decoded->'value'->'6'->>'3' FROM biome_set_item
                    WHERE set_name = 'App.Intents.IndexedEntity' AND sequence_number = 1""")[0]
    assert title == "Sam Sample note"
    assert q("SELECT count(*) FROM biome_set_item WHERE container = 'v1+lzfse'")[0][0] == 2
    assert q("SELECT stream FROM biome_record WHERE grp = 'portrait'")[0][0] == "rankedSocialHighlights"

    # people across sources
    sources = {r[0] for r in q("SELECT DISTINCT source FROM person_mention")}
    assert sources == {"graph", "photos", "interactionC", "contacts"}
    assert q("SELECT keywords FROM interaction WHERE pk = 10")[0][0] == ["lunch"]
    meta = json.loads(q("SELECT metadata FROM kc_event WHERE stream = '/app/usage'")[0][0])
    assert meta["reason"] == "user"

    # mirror: long-tail tables land in their own schema; FTS shadows skipped
    m = {(r[0], r[1]): r[2] for r in q("SELECT schema_name, table_name, rows FROM mirror_table")}
    assert m[("ip_artifacts_siri_remembers_view", "interactions")] == 2
    assert ("ip_ontology", "class") in m and ("biome_sync_sync", "DevicePeer") in m
    assert not any("FTS_data" in t for _, t in m)
    assert q("SELECT mixed FROM ip_artifacts_siri_remembers_view.interactions ORDER BY rowid") == [("5",), ("five",)]

    # re-ingest replaces rather than duplicates
    assert store.ingest(snap, db) == counts
    assert q("SELECT count(*) FROM kg_fact")[0][0] == 10
    con.close()


def test_api_facade_and_views(snapshot_dir, tmp_path):
    from applekg import AppleData, known_fields

    db = tmp_path / "kg.duckdb"
    store.ingest(snapshot.Snapshot(snapshot_dir), db)
    with AppleData(db) as d:
        names = {(t["schema"], t["name"]) for t in d.tables()}
        assert ("main", "app_focus") in names and ("main", "indexed_entity") in names
        assert {p["source"] for p in d.people()} == {"graph", "photos", "interactionC", "contacts"}
        ent = d.entity(2)
        assert any(f["predicate"] == "PS33" for f in ent["facts"]) and ent["edges"][0]["predicate"] == "PS500"
        kinds = {r["kind"] for r in d.timeline("2023-01-01", "2023-12-31")}
        assert {"interaction", "knowledgeC", "photo"} <= kinds
        items = d.set_items("App.Intents.IndexedEntity", source="com.apple.Notes")
        assert len(items) == 2
        assert d.sql("SELECT count(*) n FROM indexed_entity")[0]["n"] == 3
    assert known_fields.named("App.InFocus", {"6": "com.apple.Safari", "3": 1}) == {
        "bundle_id": "com.apple.Safari", "starting": 1}
