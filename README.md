# applekg-reader

A reader/web app for the Apple knowledge graph on MacOS.

- IntelligencePlatform knowledge graph (`graph.db` and its derived databases)
- Biome SEGB event streams
- The older CoreDuet, Suggestions, Screen Time, Photos, Contacts, and Calendar stores. 

A shell script copies the stores read-only (it needs Full Disk Access); the library parses the copies and loads them into DuckDB. 

## Dependencies

- duckdb
- uv
- Just
- Python3.13


## Sync
These need to be run in a terminal; having Full Disk Access.

As a normal user:
```bash
# base data
tools/sync-apple-stores.sh

# include Contacts and Calendar
tools/sync-apple-stores.sh --all
```

Requires root:
```bash
sudo tools/sync-apple-stores.sh --system --groups coreduet_system,biome_system
```

## Ingest
Run wherever; ingests into duckdb:

```bash
just ingest
```

## View
This will open default browser to localhost:8765.

```bash
just view
```