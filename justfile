# Apple on-device knowledge PoC

# List all recipes
default:
    @just --list

# Update the live copy data/snapshots/current (run from a terminal with Full Disk Access)
sync *ARGS:
    tools/sync-apple-stores.sh {{ARGS}}

# Point-in-time copy of the live copy -> data/backups/<UTC>
backup:
    tools/sync-apple-stores.sh --backup

# Show what sync would copy, with sizes
sync-dry-run:
    tools/sync-apple-stores.sh --dry-run

# Schema-only inventory of the latest snapshot -> inventory/
inventory SNAP="":
    uv run applekg inventory {{SNAP}}

# Run every reader into the master store data/applekg.duckdb (the live copy by default)
ingest SNAP="":
    uv run applekg ingest {{SNAP}}

# Add table descriptions to the existing store, without re-ingesting (for Mike)
comment:
    uv run applekg comment

# Class and predicate counts from graph.db
graph SNAP="":
    uv run applekg graph {{SNAP}}

# A few masked rows of one table, e.g. just peek intelligence_platform/graph.db stable_graph
peek DB TABLE="" *FLAGS:
    uv run applekg peek {{DB}} {{TABLE}} {{FLAGS}}

# A few masked items of one Biome Set.db (--shape for field types only)
peek-set DB *FLAGS:
    uv run applekg peek-set {{DB}} {{FLAGS}}

# Print the master schema (DuckDB DDL)
schema:
    uv run applekg schema

# A few masked records of one Biome stream (written records by default)
peek-stream STREAM *FLAGS:
    uv run applekg peek-stream {{STREAM}} {{FLAGS}}

# Build the fake store (invented data, same schema) -> mock/applekg-mock.duckdb
mock:
    uv run applekg mock

# Browse your real store in the browser (http://127.0.0.1:8765)
view:
    uv run applekg view

# Browse the fake store (safe for screenshots, demos and UI work)
view-mock:
    uv run applekg view --mock

# Open the DuckDB store (for Mike; Claude is blocked from this by the guard hook)
duck:
    duckdb data/applekg.duckdb

# Run tests
test:
    uv run pytest -q
