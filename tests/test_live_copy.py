"""The single live copy written by tools/sync-apple-stores.sh, and no double counting."""

import shutil
import sqlite3

from applekg import snapshot, store


def test_live_copy_is_preferred(tmp_path):
    base = tmp_path / "snapshots"
    (base / "20260101T000000Z").mkdir(parents=True)
    assert [s.name for s in snapshot.live_snapshots(base)] == ["20260101T000000Z"]  # older layout
    (base / "current").mkdir()
    assert [s.name for s in snapshot.live_snapshots(base)] == ["current"]
    assert snapshot.latest_snapshot(base).name == "current"


def test_working_copy_refreshes_when_the_live_copy_changes(tmp_path):
    root = tmp_path / "current"
    db = root / "g" / "x.db"
    db.parent.mkdir(parents=True)
    sqlite3.connect(db).executescript("CREATE TABLE t (v); INSERT INTO t VALUES (1);").close()
    snap = snapshot.Snapshot(root)
    work = tmp_path / "work"
    w = snapshot.working_copy(db, snap, work)
    assert sqlite3.connect(w).execute("SELECT count(*) FROM t").fetchone()[0] == 1
    # a later sync replaces the file in place, possibly with an older mtime
    st = db.stat()
    sqlite3.connect(db).executescript("INSERT INTO t VALUES (2);").close()
    import os
    os.utime(db, ns=(st.st_atime_ns, st.st_mtime_ns - 10**9))
    w = snapshot.working_copy(db, snap, work)
    assert sqlite3.connect(w).execute("SELECT count(*) FROM t").fetchone()[0] == 2
    assert snapshot.working_copy(db, snap, work) == w  # unchanged: re-used


def test_prune_removes_rows_of_other_snapshots(snapshot_dir, tmp_path):
    db = tmp_path / "kg.duckdb"
    old = snapshot_dir
    live = snapshot_dir.parent / "current"
    shutil.copytree(old, live)
    for s in (old, live):
        store.ingest(snapshot.Snapshot(s), db, steps=["catalog", "contacts"])
    removed = store.prune_snapshots(["current"], db)
    assert removed > 0
    con = store.connect(db, read_only=True)
    try:
        assert {r[0] for r in con.execute("SELECT DISTINCT snapshot FROM contact").fetchall()} == {"current"}
        assert {r[0] for r in con.execute("SELECT snapshot FROM snapshot").fetchall()} == {"current"}
    finally:
        con.close()
