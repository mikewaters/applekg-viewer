# Runbook

## 1. Sync the stores (needs Full Disk Access)

Use a terminal app that has Full Disk Access (System Settings > Privacy &
Security > Full Disk Access), and restart it after granting.

    cd ~/Develop/biome-dev
    tools/sync-apple-stores.sh --dry-run   # sizes only, copies nothing
    tools/sync-apple-stores.sh             # default groups
    tools/sync-apple-stores.sh --all       # also contacts and calendar
    sudo tools/sync-apple-stores.sh --system --groups coreduet_system,biome_system
                                           # root-only stores; files are chowned back to you

`--list` shows the groups; `--max-mb N` skips files over N MiB (default 4096).

There is one live copy, `data/snapshots/current/`. Each run replaces only the
groups it syncs, whole (files Apple deleted disappear too), and keeps every
other group as it was, so the three commands above can be run in any order and
any number of times without copying anything twice. A group the run cannot
read (no Full Disk Access, no sudo) keeps its previous copy. `current/` holds
`manifest.tsv` (all groups), `snapshot.txt` (with `synced.<group>=<UTC>` for
each group), and `errors.log` (last run). Apple's files are only read (copied
with `ditto`); nothing opens them with SQLite.

    just backup      # point-in-time copy of current/ -> data/backups/<UTC>/

Backups are not ingested unless you name one:
`uv run applekg ingest data/backups/<UTC>`.

## 2. Inventory and ingest (no special access)

    just inventory   # -> inventory/<UTC>.md and .json (schema only, no values)
    just ingest      # the live copy -> data/applekg.duckdb (master schema, SCHEMA.md)
    uv run applekg ingest current --steps sets,mirror   # some steps only
    just graph       # class / predicate counts
    uv run applekg schema                                 # print the master schema DDL

Ingest takes a few minutes (most of it Biome Sets: LZFSE + protobuf for
~370k items). It prints row counts per step only. Re-running replaces the
live copy's rows, and a plain `just ingest` also removes rows of any other
snapshot from the store, so nothing is counted twice.
    uv run applekg segb data/snapshots/latest/biome/streams/restricted/<Stream>/local/<file>

    just peek intelligence_platform/graph.db              # list tables
    just peek intelligence_platform/graph.db stable_graph # 5 masked rows (max 10)
    just peek-stream App.InFocus --reveal                 # truncated text, contacts still masked
    uv run applekg peek-set biome/sets/Default/App.InstalledApp/Database/Set.db --shape   # field types only

Ingest also writes a comment on every table and view: what it holds and how
sensitive it is. The text is in `src/applekg/table_docs.py`. To add or refresh
the comments in an existing store without re-ingesting, stop the viewer and run:

    just comment     # Mike only: it opens the real store; prints a count

Read them in DuckDB with
`SELECT schema_name, table_name, comment FROM duckdb_tables()` (views:
`duckdb_views()`).

## 2a. Check for iPhone data

    uv run python tools/check_iphone_data.py   # Mike only: it opens the real store

Run it after `just ingest`. It reads the store read-only, needs no Full Disk
Access, and prints device types, OS builds, stream names, counts and dates.
It prints no device names, identifiers or contents. The last line is:

- **YES**: live Biome records from an iPhone are in the store. The list above
  shows which streams and dates.
- **UNCLEAR**: there are remote records, but their device is not in Biome's
  device list.
- **NO**: no live iPhone records in this copy. Turn on Screen Time's "Share
  Across Devices" on the iPhone and the Mac, give iCloud time to sync, then
  sync and ingest again. That setting is documented for app usage
  (https://github.com/ActivityWatch/aw-import-screentime); whether it affects
  other streams is not known.

Only some of the iPhone's Biome data syncs to the Mac. Nothing found so far
shows that its knowledge graph does, so treat `kg_*` as the Mac's own graph.
Details: `docs/IPHONE_BACKUP_DESIGN.md` §3.

## 2b. Viewer

    just view        # real store, http://127.0.0.1:8765 (Mike only)
    just view-mock   # fake store; the only one Claude may open or screenshot
    just mock        # rebuild the fake store

Claude tests UI changes against the mock store only: the real store must not
reach its browser tools, since screenshots and page text go through the API.
Stop the server with Ctrl-C.

## 3. Privacy

Everything under `data/` is personal data. It is git-ignored and created
mode 700. Delete a snapshot with `rm -rf data/snapshots/<UTC> data/work/<UTC>`.

Whole stores must not pass through Claude's API. Claude sees only schema
(`inventory/`, which holds no values) and small masked samples from the
`peek`, `peek-stream` and `segb` commands (at most 10 rows, free text masked,
e-mail/phone/URL paths masked even with `--reveal`, 12,000-character cap).
This is enforced for Claude by `.claude/settings.json`:

- `Read(./data/**)` and `Edit(./data/**)` are denied (also covers Grep/Glob).
- `tools/guard-data-access.sh` (PreToolUse hook on Bash) refuses any shell
  command that touches `data/`, `*.duckdb`, Apple's store folders or
  applekg internals, unless it is one plain allowed `applekg`/`just` command.

To loosen or remove the guardrails, edit or delete `.claude/settings.json`.
Ingest into DuckDB runs locally and prints counts only.
