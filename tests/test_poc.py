from __future__ import annotations

import hashlib
import json
import sqlite3
from pathlib import Path

import pytest

from applekg import inventory, protobuf, segb, snapshot, store
from applekg.graph import KnowledgeGraph, entity_ref

from .conftest import pb_bytes, pb_varint, write_graph, write_segb2


@pytest.fixture(autouse=True)
def isolated_data(tmp_path, monkeypatch):
    monkeypatch.setattr(snapshot, "WORK_DIR", tmp_path / "work")


def _digest(root: Path) -> dict[str, str]:
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


def test_protobuf_decodes_nested_and_text():
    msg = pb_bytes(1, b"hello world") + pb_varint(2, 300) + pb_bytes(3, pb_varint(1, 7))
    fields = protobuf.decode(msg)
    assert [f.number for f in fields] == [1, 2, 3]
    assert fields[0].value == "hello world"
    assert fields[1].value == 300
    assert fields[2].value[0].value == 7
    assert protobuf.shape(fields) == {"1": "string", "2": "varint", "3": "message", "3.1": "varint"}
    assert protobuf.try_decode(b"\xff\xff\xff") is None


def test_segb_v1_and_v2(snapshot_dir):
    v2 = snapshot_dir / "biome/streams/restricted/App.InFocus/local/100"
    v1 = snapshot_dir / "biome/streams/public/Old.Stream/local/1"
    assert segb.segb_version(v2) == 2 and segb.segb_version(v1) == 1
    recs = list(segb.read_file(v2))
    assert [r.state for r in recs] == ["Written", "Written", "Deleted"]
    assert all(r.crc_ok for r in recs)
    assert recs[0].timestamp.year == 2023 and recs[0].timestamp.tzinfo is not None
    assert recs[0].location.stream == "App.InFocus" and recs[0].location.origin == "local"
    assert protobuf.strings(recs[0].decoded())[0] == ("1", "com.apple.Safari")
    (r1,) = segb.read_file(v1)
    assert r1.segb_version == 1 and r1.crc_ok and r1.timestamp2 is not None


def test_graph_reader(snapshot_dir):
    ip = snapshot_dir / "intelligence_platform"
    with KnowledgeGraph(ip / "graph.db", ip / "ontology.db") as kg:
        assert kg.fact_tables() == ["stable_graph", "event_graph", "expired_stable_graph", "expired_event_graph"]
        assert kg.current_user() == 1
        assert kg.name_of(2) == "Sam Sample"
        assert ("SB104", "person", 2) in kg.classes()
        assert kg.label("PS500") == "employer"
        edge = [f for f in kg.describe_entity(2) if f.relationship_predicate == "PS45"][0]
        assert entity_ref(edge.object) == 3 and kg.name_of(entity_ref(edge.object)) == "Example Corp"


def test_working_copy_folds_wal_and_leaves_source_alone(tmp_path):
    src = tmp_path / "snap" / "graph.db"
    con = write_graph(src, wal=True)  # keeps the WAL un-checkpointed
    try:
        before = _digest(src.parent)
        assert (src.parent / "graph.db-wal").stat().st_size > 0
        wc = snapshot.working_copy(src, work_dir=tmp_path / "work")
        assert _digest(src.parent) == before
        ro = snapshot.open_readonly(wc)
        assert ro.execute("SELECT count(*) FROM stable_graph WHERE predicate='PS37'").fetchone()[0] == 1
        ro.close()
    finally:
        con.close()


def test_inventory_has_schema_but_no_values(snapshot_dir, tmp_path):
    snap = snapshot.Snapshot(snapshot_dir)
    before = _digest(snapshot_dir)
    j, m = inventory.write(snap, tmp_path / "inv")
    assert _digest(snapshot_dir) == before, "inventory must not modify the snapshot"
    inv = json.loads(j.read_text())
    dbs = {d["path"]: d for d in inv["databases"]}
    assert {"graph.db", "ontology.db", "sync/sync.db", "knowledgeC.db"} <= set(dbs)
    tables = {t["name"]: t for t in dbs["graph.db"]["tables"]}
    assert tables["stable_graph"]["rows"] == 9
    streams = {s["stream"]: s for s in inv["streams"]}
    assert streams["App.InFocus"]["records"] == 3
    assert streams["App.InFocus"]["states"] == {"Written": 2, "Deleted": 1}
    assert streams["App.InFocus"]["field_shape"]["4.1"] == "string"
    text = j.read_text() + m.read_text()
    for secret in ("Sam Sample", "com.apple.Safari", "/Users/x"):
        assert secret not in text


def test_ingest_into_duckdb(snapshot_dir, tmp_path):
    snap = snapshot.Snapshot(snapshot_dir)
    db = tmp_path / "kg.duckdb"
    counts = store.ingest(snap, db, steps=["graph", "streams"])
    assert counts == {"graph": 10, "streams": 5}
    con = store.connect(db)
    who = con.execute(
        "SELECT o.object FROM kg_fact e JOIN kg_fact o ON o.subject = e.object_entity AND o.predicate='PS33' "
        "WHERE e.predicate_label='employer' AND e.relationship_predicate='PS45'"
    ).fetchone()[0]
    assert who == "Example Corp"
    assert con.execute("SELECT count(*) FROM biome_record WHERE stream='App.InFocus' AND decoded IS NOT NULL").fetchone()[0] == 3
    # re-ingest replaces, not duplicates
    assert store.ingest(snap, db, steps=["graph", "streams"]) == counts
    assert con.execute("SELECT count(*) FROM kg_fact").fetchone()[0] == 10
    con.close()


def test_redact_masks_free_text_and_contacts():
    from applekg import redact

    assert redact.text("Sam Sample") == "<text len=10>"
    assert redact.text("Sam") == "<text len=3>"
    assert redact.text("first.last") == "<text len=10>"
    assert redact.text("sam@example.com") == "<email>"
    assert redact.text("+1 (555) 010-9999") == "<phone>"
    for keep in ("PS33", "SB104", "nm_isCurrentUser", "com.apple.Safari", "2025-01-02", "true"):
        assert redact.text(keep) == keep
    shown = redact.text("Call Sam at sam@example.com or https://example.com/private/path", reveal=True)
    assert "sam@example.com" not in shown and "private" not in shown and len(shown) < 60
    assert redact.value(b"\x00\x01").startswith("<blob 2 B")
    assert redact.clamp_rows(500) == redact.MAX_ROWS


def test_peek_is_capped_and_masked(snapshot_dir, capsys):
    from applekg import cli

    cli.main(["peek", "intelligence_platform/graph.db", "stable_graph", "--rows", "50", "--snapshot", str(snapshot_dir)])
    out = capsys.readouterr().out
    rows = [line for line in out.splitlines() if line.startswith("{")]
    assert len(rows) == 9  # table has 9 rows, cap is 10
    assert "Sam Sample" not in out and "Alex Example" not in out and "PS33" in out
    cli.main(["peek-stream", "App.InFocus", "--snapshot", str(snapshot_dir)])
    out = capsys.readouterr().out
    assert "App.InFocus" in out and "nested text here" not in out and "com.apple.Safari" in out
