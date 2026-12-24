"""applekg command line.

    applekg snapshots                 list synced snapshots
    applekg inventory [SNAP]          schema-only inventory -> inventory/<SNAP>.{md,json}
    applekg ingest [SNAP]             run every reader into data/applekg.duckdb (prints counts only);
                                      no SNAP = every snapshot; --steps graph,sets,...
    applekg comment                   add table descriptions to the existing store (docs/DATA_PRIVACY.md)
    applekg schema                    print the master schema (DuckDB DDL)
    applekg graph [SNAP]              class and predicate counts from graph.db
    applekg peek DB [TABLE]           a few masked rows of one table (DB relative to the snapshot,
                                      e.g. intelligence_platform/graph.db); no TABLE lists tables
    applekg peek-stream STREAM        a few masked records of one Biome stream
    applekg peek-set SETDB             a few masked items of one Biome Set.db
    applekg segb FILE                 a few masked records of one SEGB file
    applekg mock                      build a fake store from invented data -> mock/applekg-mock.duckdb
    applekg view [--mock]             browser viewer (127.0.0.1:8765); --mock shows the fake store

Every command that shows row values goes through applekg.redact: at most
10 rows/records, free text masked (or, with --reveal, truncated with e-mail,
phone and URL paths still masked), output capped at 12,000 characters.

Copying from Apple's folders is done by tools/sync-apple-stores.sh, which
needs Full Disk Access. Everything here works on the copies.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from . import biome_sets, codec, inventory, protobuf, redact, segb, store
from .graph import KnowledgeGraph
from .snapshot import SNAPSHOTS_DIR, Snapshot, latest_snapshot, live_snapshots, open_readonly, working_copy


def _snap(arg: str | None) -> Snapshot:
    if not arg:
        return latest_snapshot()
    p = Path(arg)
    return Snapshot(p if p.is_absolute() or p.exists() else SNAPSHOTS_DIR / arg)


def _print(s: str) -> None:
    print(redact.cap_output(s))


def _record_line(i: int, r: segb.BiomeRecord, reveal: bool) -> str:
    head = f"#{i} {r.location.stream} v{r.segb_version} {r.location.origin} {r.state} {r.timestamp} crc_ok={r.crc_ok} {len(r.data)}B"
    fields = r.decoded() if r.data else None
    body = json.dumps(redact.fields(fields, reveal), default=str) if fields is not None else "(not protobuf)"
    return head + "\n  " + body


def cmd_peek(args) -> str:
    snap = _snap(args.snapshot)
    db = (snap.root / args.db).resolve()
    if snap.root.resolve() not in db.parents:
        raise SystemExit("DB must be inside the snapshot")
    con = open_readonly(working_copy(db, snap))
    try:
        if not args.table:
            rows = con.execute(
                "SELECT name, type FROM sqlite_master WHERE type IN ('table','view') ORDER BY name"
            ).fetchall()
            return "\n".join(f"{r[1]:<5} {r[0]}" for r in rows)
        tables = {r[0] for r in con.execute("SELECT name FROM sqlite_master WHERE type IN ('table','view')")}
        if args.table not in tables:
            raise SystemExit(f"no table {args.table!r}")
        n = redact.clamp_rows(args.rows)
        where, params = "", [n]
        if args.where:
            col, _, val = args.where.partition("=")
            cols_ok = {r[1] for r in con.execute(f'PRAGMA table_info("{args.table}")')}
            if col not in cols_ok:
                raise SystemExit(f"no column {col!r}")
            where, params = f' WHERE "{col}" = ?', [val, n]
        cur = con.execute(f'SELECT * FROM "{args.table}"{where} LIMIT ?', params)
        cols = [d[0] for d in cur.description]
        out = [f"{args.db} :: {args.table} (first {n} rows, {'revealed' if args.reveal else 'masked'})"]
        for row in cur.fetchall():
            out.append(json.dumps({c: redact.value(v, args.reveal) for c, v in zip(cols, row)}, default=str))
        return "\n".join(out)
    finally:
        con.close()


def cmd_peek_stream(args) -> str:
    snap = _snap(args.snapshot)
    n = redact.clamp_rows(args.records)
    out: list[str] = []
    for path in segb.iter_streams(snap.group_root("biome")):
        if segb.locate(path).stream != args.stream:
            continue
        for r in segb.read_file(path):
            if args.state and r.state != args.state:
                continue
            out.append(_record_line(len(out), r, args.reveal))
            if len(out) >= n:
                return "\n".join(out)
    return "\n".join(out) or f"no records for stream {args.stream!r}"


def cmd_stats() -> str:
    """Row counts of the master store's tables and views, and mirror problems. No values."""
    con = store.connect(store.DEFAULT_DB, read_only=True)
    try:
        out = ["master tables and views (rows per snapshot):"]
        rels = con.execute("""SELECT table_name, table_type FROM information_schema.tables
                              WHERE table_schema = 'main' AND table_name <> 'applekg_meta' ORDER BY 1""").fetchall()
        for name, kind in rels:
            try:
                rows = con.execute(f'SELECT snapshot, count(*) FROM "{name}" GROUP BY 1 ORDER BY 1').fetchall()
                per = ", ".join(f"{s}: {n}" for s, n in rows) or "0"
            except duckdb_errors() as e:
                per = f"error {type(e).__name__}: {str(e)[:120]}"
            out.append(f"  {name:<22} {'view ' if kind == 'VIEW' else ''}{per}")
        out.append("\ntop Biome streams (records, written, decoded, by origin):")
        for row in con.execute("""SELECT stream, count(*), count(*) FILTER (state = 'Written'),
                                         count(decoded), string_agg(DISTINCT origin, ',')
                                  FROM biome_record GROUP BY 1 ORDER BY 2 DESC LIMIT 12""").fetchall():
            out.append(f"  {row[0]:<48} {row[1]:>8} {row[2]:>8} {row[3]:>8}  {row[4]}")
        n_schemas, n_tables, n_rows = con.execute(
            "SELECT count(DISTINCT schema_name), count(*), sum(rows) FROM mirror_table WHERE skipped IS NULL").fetchone()
        out.append(f"\nmirrored: {n_tables} tables in {n_schemas} schemas, {n_rows} rows")
        out.append("not mirrored:")
        for s, t, r, why in con.execute("""SELECT schema_name, table_name, rows, skipped FROM mirror_table
                                           WHERE skipped IS NOT NULL ORDER BY 1, 2""").fetchall():
            out.append(f"  {s}.{t} ({r} rows): {why}")
        return "\n".join(out)
    finally:
        con.close()


def duckdb_errors():
    import duckdb

    return duckdb.Error


def cmd_peek_set(args) -> str:
    snap = _snap(args.snapshot)
    db = (snap.root / args.db).resolve()
    if snap.root.resolve() not in db.parents:
        raise SystemExit("DB must be inside the snapshot")
    n = redact.clamp_rows(args.items)
    loc = biome_sets.locate_set(db)
    out = [f"{loc.key} (first {n} items, {'revealed' if args.reveal else 'masked'})"]
    for i, it in enumerate(biome_sets.read_set(working_copy(db, snap), loc)):
        if i >= n:
            break
        chain = codec.unwrap(it.content)[0] if it.content else ""
        cf, mf = it.content_fields(), it.metacontent_fields()
        out.append(f"#{i} seq={it.sequence_number} written={it.written_at} deleted={it.deleted_at} content={len(it.content or b'')}B[{chain}]")
        out.append("  content: " + (json.dumps(protobuf.shape(cf)) if args.shape else json.dumps(redact.fields(cf, args.reveal))) if cf else "  content: -")
        out.append("  meta:    " + (json.dumps(protobuf.shape(mf)) if args.shape else json.dumps(redact.fields(mf, args.reveal))) if mf else "  meta: -")
        if it.fields:
            out.append("  fields:  " + json.dumps({k: redact.value(v, args.reveal) for k, v in it.fields.items()}, default=str))
    return "\n".join(out)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="applekg", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("snapshots")
    for name in ("inventory", "graph"):
        p = sub.add_parser(name)
        p.add_argument("snapshot", nargs="?")
    p = sub.add_parser("ingest")
    p.add_argument("snapshot", nargs="?", help="default: every snapshot")
    p.add_argument("--steps", default=",".join(store.STEPS), help="comma list of: " + ",".join(store.STEPS))
    sub.add_parser("comment")
    sub.add_parser("schema")
    sub.add_parser("stats")
    sub.add_parser("mock")
    p = sub.add_parser("view")
    p.add_argument("--mock", action="store_true", help="view the fake store (mock/applekg-mock.duckdb)")
    p.add_argument("--db", type=Path, help="a DuckDB store to view (default: data/applekg.duckdb)")
    p.add_argument("--port", type=int, default=8765)
    p.add_argument("--no-show", action="store_true", help="don't open a browser tab")
    p = sub.add_parser("peek")
    p.add_argument("db")
    p.add_argument("table", nargs="?")
    p.add_argument("--rows", type=int, default=5)
    p.add_argument("--where", help="COLUMN=VALUE equality filter, e.g. predicate=PS598")
    p.add_argument("--reveal", action="store_true")
    p.add_argument("--snapshot")
    p = sub.add_parser("peek-stream")
    p.add_argument("stream")
    p.add_argument("--records", type=int, default=5)
    p.add_argument("--state", default="Written", help="Written (default), Deleted, or '' for all")
    p.add_argument("--reveal", action="store_true")
    p.add_argument("--snapshot")
    p = sub.add_parser("peek-set")
    p.add_argument("db", help="Set.db path relative to the snapshot")
    p.add_argument("--items", type=int, default=3)
    p.add_argument("--shape", action="store_true", help="field types only, no values")
    p.add_argument("--reveal", action="store_true")
    p.add_argument("--snapshot")
    p = sub.add_parser("segb")
    p.add_argument("file")
    p.add_argument("--limit", type=int, default=5)
    p.add_argument("--reveal", action="store_true")
    args = ap.parse_args(argv)

    if args.cmd == "snapshots":
        for p in sorted(SNAPSHOTS_DIR.iterdir()) if SNAPSHOTS_DIR.is_dir() else []:
            if p.is_dir() and not p.is_symlink():
                print(p.name)
        return 0
    if args.cmd == "inventory":
        j, m = inventory.write(_snap(args.snapshot))
        print(f"wrote {j}\nwrote {m}")
        return 0
    if args.cmd == "ingest":
        snaps = [_snap(args.snapshot)] if args.snapshot else live_snapshots()
        steps = [s.strip() for s in args.steps.split(",") if s.strip()]
        import duckdb

        try:
            for snap in snaps:
                store.ingest(snap, steps=steps, progress=lambda m: print(m, flush=True))
            if not args.snapshot and snaps:
                # Rows from snapshots that are no longer synced would double-count.
                n = store.prune_snapshots([s.name for s in snaps])
                if n:
                    print(f"removed {n} rows of older snapshots from the store")
        except duckdb.IOException as e:
            if "lock" in str(e).lower():
                sys.exit("the store is open in another program (probably `applekg view`); "
                         "stop it and run ingest again")
            raise
        print(f"database: {store.DEFAULT_DB}")
        return 0
    if args.cmd == "comment":
        import duckdb

        try:
            print(f"commented on {store.comment()} tables and views")
        except FileNotFoundError as e:
            sys.exit(f"no store at {e}: run `applekg ingest` first")
        except duckdb.IOException as e:
            if "lock" in str(e).lower():
                sys.exit("the store is open in another program (probably `applekg view`); "
                         "stop it and run comment again")
            raise
        return 0
    if args.cmd == "schema":
        print(store.schema_sql())
        return 0
    if args.cmd == "stats":
        _print(cmd_stats())
        return 0
    if args.cmd == "mock":
        from . import mock

        for table, n in mock.build().items():
            print(f"{table}: {n} rows")
        print(f"database: {mock.MOCK_DB}")
        return 0
    if args.cmd == "view":
        from . import mock, viewer

        db = args.db or (mock.MOCK_DB if args.mock else store.DEFAULT_DB)
        if args.mock and not db.exists():
            mock.build(db)
        if not db.exists():
            sys.exit(f"no store at {db}: run `applekg ingest` (or `applekg mock`) first")
        viewer.run(db, port=args.port, show=not args.no_show)
        return 0
    if args.cmd == "graph":
        snap = _snap(args.snapshot)
        root = snap.group_root("intelligence_platform")
        onto = root / "ontology.db"
        lines: list[str] = []
        with KnowledgeGraph(working_copy(root / "graph.db", snap),
                            working_copy(onto, snap) if onto.exists() else None) as kg:
            lines += [f"{t}: {kg.count(t)} rows" for t in kg.fact_tables()]
            lines.append("\nclasses:")
            lines += [f"  {c:<24} {redact.text(l, True):<40} {n}" for c, l, n in kg.classes()]
            lines.append("\npredicates:")
            lines += [f"  {c:<24} {redact.text(l, True):<40} {n}" for c, l, n in kg.predicates()]
        _print("\n".join(lines))
        return 0
    if args.cmd == "peek":
        _print(cmd_peek(args))
        return 0
    if args.cmd == "peek-stream":
        _print(cmd_peek_stream(args))
        return 0
    if args.cmd == "peek-set":
        _print(cmd_peek_set(args))
        return 0
    if args.cmd == "segb":
        n = redact.clamp_rows(args.limit)
        out = []
        for i, r in enumerate(segb.read_file(Path(args.file))):
            if i >= n:
                break
            out.append(_record_line(i, r, args.reveal))
        _print("\n".join(out))
        return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
