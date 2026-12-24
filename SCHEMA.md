# applekg master schema

One DuckDB file, `data/applekg.duckdb`, holds everything the readers
extract from the synced Apple stores. `uv run applekg ingest` builds it from
the live copy `data/snapshots/current/` (re-running replaces its rows,
never duplicates them). The DDL is `src/applekg/schema.sql`; print it with
`uv run applekg schema`.

What each table means for privacy is in `docs/DATA_PRIVACY.md`. The same text
is stored as a comment on every table and view.

Conventions:

- Every row has `snapshot` (e.g. `20261221T020024Z`). User stores and system
  stores (sudo sync) are separate snapshots; later syncs sit beside earlier
  ones, so you can diff them.
- `grp` is the sync group the file came from (`intelligence_platform`,
  `biome`, `biome_system`, `coreduet_system`, `knowledge`, `photos`, ...).
- Times are `TIMESTAMPTZ` in UTC. The readers convert Cocoa seconds, Unix
  seconds and Unix microseconds (`applekg.codec`).
- Decoded protobuf is JSON keyed by field number, nested for sub-messages,
  lists for repeated fields: `{"1": "x", "4": {"2": 7}, "5": ["a", "b"]}`.
  Read a value with `decoded->>'$."4"."2"'`. Names for the fields we have
  identified are in `src/applekg/known_fields.py` and in the views below.
- Decoded blobs (`*_decoded`) are `{"$bytes": n, "container": "v1+lzfse",
  "format": "protobuf" | "plist" | "json" | "text" | "binary", "value": ...}`.

## 1. Catalog

| table | one row per | key columns |
|---|---|---|
| `snapshot` | ingested snapshot | snapshot, host_os, hardware, groups |
| `source_file` | file in the snapshot | grp, relpath, bytes, mtime, kind |
| `mirror_table` | mirrored SQLite table (section 7) | grp, relpath, schema_name, table_name, rows, skipped |

## 2. Knowledge graph (`intelligence_platform/graph.db`, `ontology.db`)

| table / view | contents |
|---|---|
| `kg_fact` | every row of `stable_graph`, `event_graph`, `expired_*`: subject (entity id), predicate (+ label), object, `object_entity` (when the object is `md:<id>`), `relationship_id` (0 = simple fact), `relationship_predicate` (qualifier of a reified edge), confidence, `source_mask`, `source_key`, ts |
| `kg_label` | ontology code → label for predicates and classes |
| view `kg_entity` | one row per entity: class code/label, name (PS33), `is_current_user` |
| view `kg_edge` | one row per reified edge: predicate, `qualifiers` JSON (`{"PS1": "CS165", "PS45": "md:3", "nm_confidence": "0.98"}`), `target_entity` |

The full ontology (classes, predicates, inheritance, domains, ranges,
relationship types) is mirrored as `ip_ontology.*`.

Useful codes: PS1 is-a, PS33 name, PS72 identifier, PS102 same-as,
PS520 has-contact-information, PS598 has-association, PS753 group-includes,
PS194 published-by, SB104 person, SB10 organization, SB144 software.

## 3. Biome event streams (SEGB files)

`biome_record`: one row per record from any SEGB file in any group (Biome,
system Biome, PersonalizationPortrait, Suggestions): stream, visibility,
origin (`local`, `remote`, `local/tombstone`, `remote/tombstone`), device, file, offset, SEGB version,
state (Written / Deleted), ts, crc_ok, payload (raw), decoded (JSON).
Deleted records are tombstones; their payload is usually not decodable.

`device` is empty for this Mac's own records. For `remote` records it is the
ID of the device that wrote them, and matches `device_identifier` in
`biome_sync_sync."DevicePeer"` (compare in upper case). `platform` there is
1 iPad, 2 iPhone, 3 and 4 Mac, 6 Watch. Section 8 has a query for iPhone
records. `kg_fact` has no such column.

Views over identified streams:

| view | from | columns |
|---|---|---|
| `app_focus` | `App.InFocus` | ts, bundle_id, starting (true = came to front), short_version, origin, device |

## 4. Biome Sets (`Biome/sets/**/Set.db`)

| table / view | contents |
|---|---|
| `biome_set_item` | one row per item instance: `set_key`, `set_name`, `associated_set`, `source_identifier` (app), hashes, sequence, `written_at`, `deleted_at`, `container`, `content_decoded`, `metacontent_decoded`, `fields` (indexed columns) |
| `biome_set_state` | each Set.db's `keyvalue` (lastDeltaDate, ...) |
| view `installed_app` | bundle_id, name, version, written/deleted |
| view `indexed_entity` | Apple Intelligence's App Intents index: app, type_identifier, entity_id, decoded content |

The biggest sets on this Mac are `App.Intents.IndexedEntity` for Mail,
Safari, Photos, Podcasts and Messages, `Cascade.CachedDocument`, and the
`TextUnderstanding.Extracted.*` sets (events, flights, hotels, restaurants,
deliveries, locations). Field shapes for every set are in
`inventory/<snapshot>.md` ("Set field shapes").

## 5. People and communication

| table | source | contents |
|---|---|---|
| `interaction` | interactionC.db `ZINTERACTIONS` | app, direction (+label), mechanism, start/end, account, group name, `sender_pk`, `recipient_pks[]`, `keywords[]` |
| `interaction_contact` | interactionC.db `ZCONTACTS` | handle, display name, `person_id` (Contacts id), send/receive counts, first/last dates |
| `photo_person` | Photos `ZPERSON` | names, face count, verified type, `md_id` (graph link), `contact_matching` |
| `photo_face` | Photos `ZDETECTEDFACE` | person ↔ asset, quality |
| `contact` | every `AddressBook-v22.abcddb` (`ZABCDRECORD` + multi-value tables) | uid, kind (person / organization), names, organisation, job, birthday, created/modified, `is_me`, `emails[]`, `phones[]`, `groups[]`, `details` JSON (labelled emails, phones, addresses, urls, related names, social profiles), `source` (which account's database) |
| view `person_mention` | graph, Photos, interactionC, Contacts | source, key, display_name, contact_id, weight |

Contacts are read from each account database under `contacts/Sources/<id>/`
and from the top-level cache, so one person can appear once per account.
interactionC's `person_id` and Contacts' uid share the Contacts identifier
(the part before `:ABPerson`), which `person_mention.contact_id` exposes.

## 6. Activity and media

| table | source | contents |
|---|---|---|
| `kc_event` | knowledgeC.db `ZOBJECT` events | stream (`/app/usage`, ...), start/end, typed value, bundle_id, `source` JSON, `metadata` JSON (structured + custom) |
| `photo_asset` | Photos `ZASSET` | created/added, lat/lon, kind, favourite/hidden/trashed, moment |
| `photo_moment` | Photos `ZMOMENT` | start/end, title, location, count |
| `calendar_event` | Calendar.sqlitedb `CalendarItem` (+ Calendar, Store, Location, Participant, Identity) | kind (event / reminder), summary, description, start/end, tz, all-day, calendar, store (account), location + lat/lon, status, `has_recurrences`, organizer, conference URL, due/completed (reminders), `attendees` JSON |
| `calendar_occurrence` | Calendar.sqlitedb `OccurrenceCache` | each cached occurrence of a repeating event (a window around the sync date) |
| view `calendar_entry` | both | every dated event: one-off events once, repeating events at each cached occurrence (`repeats`) |

## 7. Mirrored databases

Every other SQLite database is copied table by table into its own DuckDB
schema, named from group and path:

| schema | source |
|---|---|
| `ip_ontology` | IntelligencePlatform/ontology.db |
| `ip_artifacts_siri_remembers_view` | Siri interaction log (interactions, entities, interactionEntities) |
| `ip_artifacts_internal_views` | people/app/event subgraphs, interaction mechanisms, histograms, wifi context |
| `ip_artifacts_entitytagging_entitytagging` | relationship tags per entity (mother, friend, coworker, ...) |
| `ip_artifacts_entityrelevance_entityrelevanceinferences` | relevance scores |
| `ip_artifacts_lifeevent_lifeeventview`, `ip_globalknowledge`, `ip_behaviors`, `ip_keyvalue`, ... | other derived views |
| `biome_databases_intelligenceplatform_entity_intelligenceplatform_entity` | typed entities: Person, Location, FlightReservations, HolidayEvent, SportsTeams, software |
| `biome_sync_sync` | Biome sync: DevicePeer, CKAtom, SyncSessionLog |
| `sugg_entities` | Siri Suggestions: entities, contact details, events, urls |
| `portrait_ppsqldatabase` | PersonalizationPortrait: named entities, topics, locations, sources |
| `siri_sirianalytics` | Siri analytics events |
| `kc_*`, `coreduet_*` | other CoreDuet tables |

`SELECT * FROM mirror_table` lists all of them with row counts. Tables are
skipped when they are FTS shadow tables, `-fullRebuild` twins, or larger than
500,000 rows (the reason is in `skipped`). Column types are inferred from the
values; blobs are kept raw (decode with `applekg.codec.decode_blob`).

## 7b. Search

| table | source | contents |
|---|---|---|
| `search_doc` | the typed tables above (`ingest` step `search`) | one document per item: `source` (biome, biome_set, graph, contact, calendar, message_contact, interaction, knowledgeC, photo_moment, photo_person), `ref` (its key in its own table), `title`, `ts`, `body` (every string in it, decoded JSON included), `fields` (JSON of its structured values: named protobuf fields such as App.InFocus `bundle_id` / `short_version`, the raw field numbers, and the item's own columns), `doc_id` |

`search` builds a DuckDB full-text index over `title` and `body` (schema
`fts_main_search_doc`; BM25 ranking, English stemming and stopwords). The
index does not follow later changes to the table, so ingest rebuilds it.
Queries mix free words (ranked) with field filters on `fields`:
`bundle_id:ghostty` (contains, `*` wildcard), `bundle_id=com.apple.mail`
(exact), `short_version>1.4`, `face_count>=10`, `ts>2026-12-01`,
`source:biome`, `summary:"birthday party"`. With only filters, results are
newest first. `d.search_fields(source)` lists the field names.
From Python: `d.search("dentist")`, `d.search_query(...)` for paging, and
`d.search_item(source, ref, snapshot)` for the row behind a hit. In SQL:

    LOAD fts;
    SELECT * FROM (SELECT source, title, ts, fts_main_search_doc.match_bm25(doc_id, 'dentist') AS score
                   FROM search_doc) WHERE score IS NOT NULL ORDER BY score DESC LIMIT 20;

## 8. Example queries

```sql
-- Who is in the graph, by class
SELECT class_label, count(*) FROM kg_entity GROUP BY 1 ORDER BY 2 DESC;

-- Contact information edges of one entity
SELECT predicate_label, qualifiers FROM kg_edge WHERE subject = 202900260287335557;

-- Most-used apps last week
SELECT bundle_id, count(*) FROM app_focus
WHERE starting AND ts > now() - INTERVAL 7 DAY GROUP BY 1 ORDER BY 2 DESC LIMIT 20;

-- Who you message most
SELECT c.display_name, count(*) n
FROM interaction i, unnest(i.recipient_pks) r(pk)
JOIN interaction_contact c ON c.snapshot = i.snapshot AND c.pk = r.pk
WHERE i.direction = 1 GROUP BY 1 ORDER BY n DESC LIMIT 20;

-- Records synced from an iPhone, by stream
SELECT stream, count(*) AS records, min(ts) AS first, max(ts) AS last
FROM biome_record r
WHERE origin = 'remote' AND state = 'Written'
  AND EXISTS (SELECT 1 FROM biome_sync_sync."DevicePeer" p
              WHERE p.snapshot = r.snapshot AND TRY_CAST(p.platform AS INTEGER) = 2
                AND upper(CAST(p.device_identifier AS VARCHAR)) = upper(r.device))
GROUP BY 1 ORDER BY 2 DESC;

-- Extracted flights
SELECT written_at, content_decoded FROM biome_set_item
WHERE set_name = 'TextUnderstanding.Extracted.Flight' AND deleted_at IS NULL;
```
