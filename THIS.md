# applekg

Read-only parsers for Apple's on-device knowledge stores on macOS: the
IntelligencePlatform knowledge graph, Biome event streams and Sets, CoreDuet
(knowledgeC, interactionC), Photos people, Siri, Suggestions and
PersonalizationPortrait. Everything loads into one DuckDB master store.

- **SPEC.md**: what each Apple store is and what this Mac holds (section 9).
- **SCHEMA.md**: the master schema, table by table, with example queries.
- **RUNBOOK.md**: sync, ingest, the privacy guardrails.
- **docs/DATA_PRIVACY.md**: what each table holds and what it means for privacy.

## Quick start

```bash
sudo -v; tools/sync-apple-stores.sh            # in a terminal with Full Disk Access
uv run applekg ingest                          # every snapshot -> data/applekg.duckdb
duckdb data/applekg.duckdb                     # or use the Python API below
```

## Viewer

```bash
just view          # your real store, in the browser at http://127.0.0.1:8765
just view-mock     # a fake store with invented data (mock/applekg-mock.duckdb)
```

A NiceGUI app (`applekg.viewer`) over the master store, read-only and bound
to localhost. Tabs: **Overview** (counts, activity per day, biggest streams
and sets), **Search** (ranked full-text search across every source; click a
result to open it), **People** (person mentions across sources), **Contacts** (cards;
click one for all its details and the calendar events it attended),
**Calendar** (events in a date range, repeating ones expanded; click for
attendees), **Graph** (entities by
class; click one for its facts and relationships, click a relationship to
follow it), **Activity** (top apps and a merged timeline for a date range),
**Biome** (streams and Sets; click through to records and decoded JSON, with
known field names), **Photos** (moments, people by face count) and **SQL**
(any query). Every table pages through its whole result on the server: use
the page controls and rows-per-page, and click a column to sort all rows by
it, not just the visible page. The snapshot picker in the header filters
everything. A mock store shows an orange header and a MOCK DATA badge.

`applekg.mock` builds the fake store from a fixed seed: invented names, public
app bundle ids, random places. Use it for UI work, screenshots and tests, so
no real data is ever on screen. Develop against it with `just view-mock`.

## Two ways to use the library

### 1. Query the master store (recommended for tools)

```python
from applekg import AppleData

with AppleData() as d:                       # read-only connection
    d.tables()                               # every table, view and mirrored schema
    d.people(min_weight=10)                  # person mentions across graph, Photos, interactionC
    d.entity(202900260287335557)             # one graph entity: facts and reified edges
    d.timeline("2026-12-01", "2026-12-02")   # interactions, knowledgeC, app focus, photos
    d.set_items("TextUnderstanding.Extracted.Flight", limit=20)
    rel = d.df("SELECT bundle_id, count(*) FROM app_focus GROUP BY 1")   # DuckDB relation
```

### 2. Read a snapshot directly (no DuckDB)

```python
from applekg import latest_snapshot, working_copy
from applekg.graph import KnowledgeGraph
from applekg import biome_sets, segb, protobuf, known_fields
from applekg.interactions import InteractionStore
from applekg.knowledge import KnowledgeStore
from applekg.photos import PhotosLibrary

snap = latest_snapshot()
ip = snap.group_root("intelligence_platform")
with KnowledgeGraph(working_copy(ip / "graph.db", snap), working_copy(ip / "ontology.db", snap)) as kg:
    me = kg.current_user()
    kg.describe_entity(me); kg.relationships(me); kg.classes()

for path in segb.iter_streams(snap.group_root("biome")):
    for rec in segb.read_file(path):                   # BiomeRecord: stream, state, timestamp, data
        fields = rec.decoded()                          # schema-less protobuf
        known_fields.named(rec.location.stream, protobuf.to_dict(fields or []))

for db in biome_sets.iter_set_dbs(snap.group_root("biome")):
    for item in biome_sets.read_set(working_copy(db, snap)):   # SetItem
        item.content_fields(); item.metacontent_fields(); item.fields
```

Always open databases through `working_copy()`: it copies the file and its
WAL out of the snapshot and checkpoints the copy, so neither Apple's store
nor the snapshot is ever written.

## Modules

| module | reads |
|---|---|
| `snapshot` | snapshot layout, safe working copies, read-only opens |
| `codec` | Cocoa/Unix times, LZFSE (macOS libcompression), plist/NSKeyedArchiver, blob sniffing |
| `protobuf` | schema-less protobuf decode, `to_dict`, `shape`, `get` |
| `known_fields` | names for identified protobuf fields |
| `graph` | graph.db + ontology.db |
| `segb` | Biome SEGB v1/v2 streams (via ccl_segb) |
| `biome_sets` | Biome Set.db collections |
| `interactions` | interactionC.db |
| `knowledge` | knowledgeC.db |
| `photos` | Photos.sqlite people, faces, assets, moments |
| `contacts` | AddressBook-v22.abcddb cards (Contacts) |
| `calendars` | Calendar.sqlitedb events, reminders, attendees, occurrences |
| `search` | `search_doc` documents from every source + DuckDB full-text index |
| `coredata` | Core Data helpers |
| `mirror` | generic SQLite → DuckDB copier for everything else |
| `store` | the master store and ingest steps |
| `api` | `AppleData` query facade (people, entities, timeline, streams, sets, summaries) |
| `viewer` | NiceGUI browser viewer |
| `mock` | fake master store from invented data |
| `inventory`, `sqlite_introspect` | schema-only inventory |
| `redact`, `cli` | masked peeks and the command line |
