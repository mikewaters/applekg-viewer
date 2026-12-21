# Apple on-device knowledge stores: specification (draft v0.1)

Status: **draft, written before the first full snapshot.** Entries marked
**[verified]** were inspected on this Mac (macOS 27.2.1, build 26B131,
MacBookPro18,2). Entries marked **[ref]** come from the reference projects
below and must be confirmed against a snapshot. Once Mike has run
`tools/sync-apple-stores.sh`, `uv run applekg inventory` writes the exact
table/column/row-count listing to `data/inventory/<snapshot>.md`; section 9
records what changed from this draft.

## 1. Purpose and scope

Build a Python library (`applekg`) that reads Apple's on-device personal
knowledge (the knowledge graph, Biome event streams, and the older CoreDuet,
Suggestions, Screen Time and Photos stores), normalises it, and stores it in
one queryable DuckDB file owned by the user.

Non-goals for the PoC: writing back to any Apple store, decrypting protected
data, iOS backups, cloud data.

## 2. Ground rules

1. **Read-only.** Apple's stores are never opened by SQLite or any writer.
   They are copied byte-for-byte with `ditto` by `tools/sync-apple-stores.sh`.
2. **Copy before parse.** A database is always copied with its `-wal` and
   `-shm` sidecars. The parser makes a second working copy under `data/work/`
   and checkpoints the WAL there; the raw snapshot under `data/snapshots/`
   is never modified (tests assert this with SHA-256 digests).
3. **Access.** Every store below except `~/Library/Assistant` is protected by
   TCC. The sync script must run from a terminal that has Full Disk Access.
   `/private/var/db/*` stores additionally need root (`sudo ... --system`).
4. **Privacy.** Snapshots, working copies and the DuckDB file live under
   `data/` (mode 700, git-ignored). The inventory (`inventory/`) records
   schema, row counts and protobuf field shapes only, never values. Whole
   stores never pass through the model API: Claude is limited to the
   inventory and masked samples of at most 10 rows (`applekg peek`,
   `peek-stream`, `segb`; see `applekg.redact`), enforced by a Read deny
   rule on `data/**` and a Bash guard hook (`tools/guard-data-access.sh`).
   Parsing and DuckDB ingest run locally and report counts only.
5. **Time.** Unless noted, timestamps are Cocoa / Mac absolute time: seconds
   since 2001-01-01 00:00:00 UTC (add 978307200 for Unix time).

## 3. Store catalog (summary)

| # | Group (sync) | Path | Format | Purpose | Status |
|---|---|---|---|---|---|
| 1 | intelligence_platform | `~/Library/IntelligencePlatform/graph.db` | SQLite, reified triple store | Personal knowledge graph | [verified] §9 |
| 2 | intelligence_platform | `~/Library/IntelligencePlatform/ontology.db` | SQLite | Labels for class/predicate codes | [verified] §9 |
| 3 | intelligence_platform | `~/Library/IntelligencePlatform/Artifacts/**/*.db` (~49 more) | SQLite | Derived views, classifier scores, Siri interaction log | [verified] §9 |
| 4 | biome | `~/Library/Biome/streams/{restricted,public}/<Stream>/...` | SEGB v1/v2 files, protobuf records | Event streams (app focus, intents, notifications, ...) | [verified] §9 |
| 5 | biome | `~/Library/Biome/sync/sync.db` | SQLite | Cross-device / CloudKit sync state of Biome | [verified] §9 |
| 6 | knowledge | `~/Library/Application Support/Knowledge/knowledgeC.db` | SQLite (Core Data) | CoreDuet event log (legacy; being replaced by Biome) | [verified] §9 |
| 7 | coreduet_system | `/private/var/db/CoreDuet/Knowledge/knowledgeC.db`, `/private/var/db/CoreDuet/People/interactionC.db` | SQLite (Core Data) | System knowledge log; people interactions | [verified] §9, root |
| 8 | biome_system | `/private/var/db/biome/streams/...` | SEGB | System-level Biome streams | [verified] §9, root |
| 9 | suggestions | `~/Library/Suggestions/*.db` | SQLite | Siri Suggestions: entities found in Mail/Messages | [verified] §9 |
| 10 | portrait | `~/Library/PersonalizationPortrait/` | SQLite | Topics and named entities learnt from content | [verified] §9 |
| 11 | siri | `~/Library/Assistant/SiriAnalytics.db`, `LLMCache/`, vocab | SQLite, plists | Siri analytics, vocabulary, NL router index | [verified] |
| 12 | screentime | `~/Library/Group Containers/group.com.apple.ScreenTime/` | SQLite / plists | Screen Time (user container) | exists [verified], contents: only 2 plists synced |
| 13 | screentime_agent | `$(getconf DARWIN_USER_DIR)/com.apple.ScreenTimeAgent/Store/RMAdminStore-*.sqlite` | SQLite (Core Data) | Screen Time usage store | exists [verified], contents: not reached |
| 14 | photos | `~/Pictures/*.photoslibrary/database/Photos.sqlite` | SQLite (Core Data) | People, faces, moments | exists [verified], contents [verified] §9 |
| 15 | contacts (optional) | `~/Library/Application Support/AddressBook/**/*.abcddb` | SQLite (Core Data) | Contacts: a main graph source | [ref] |
| 16 | calendar (optional) | `~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb` | SQLite | Calendar: a graph source for events | [ref] |

## 4. IntelligencePlatform (`~/Library/IntelligencePlatform`)

Written by `knowledgeconstructiond` together with `intelligenceplatformd`
("analyzes the content on the device to help build a knowledge graph").
Public write-ups count ~51 SQLite databases in this folder.

### 4.1 graph.db: the personal knowledge graph [verified §9]

A reified triple store in a vocabulary of **181 entity classes and 278
predicates** (8rank write-up).

| Table | Role |
|---|---|
| `stable_graph` | Current facts about entities (people, places, orgs, ...) |
| `event_graph` | Facts about events (calendar events, activities) |
| `expired_stable_graph`, `expired_event_graph` | Withdrawn facts, kept with their confidence and time |
| `entity` | Entity registry |

Fact-table columns: `subject` (entity id, integer), `predicate` (code),
`relationshipId`, `relationshipPredicate`, `object` (literal, class code or
entity reference), `confidence` (0 to 1), `sources`, `sourceDuplicates`,
`timestamp` (Cocoa seconds).

**Reification.** An edge that needs its own confidence is several rows that
share a `relationshipId`. Example: "Sam works at Example Corp" is
`(Sam, PS500, rel 44, PS1, CS165)` (the relationship's type: employment) plus
`(Sam, PS500, rel 44, PS45, <ref to Example Corp>)`. Entity references in
`object` look like a short prefix plus the id; macknows strips 3 characters
(`substr(object, 4)`). Verified: the prefix is `md:` (§9.1).

Known codes:

| Code | Meaning |
|---|---|
| `PS1` | type of the subject (object is a class code) |
| `PS33` | name |
| `PS37` | birthday |
| `PS45` | member of / target of a relationship |
| `PS89` | alias (other name) |
| `PS102` | same as (entity resolution) |
| `PS500` | employer (range is relationship type `CS165`) |
| `PS598` / `PS599` | associated with another person (with / without known mechanism) |
| `PS396`, `PS69`, `PS72` | external identifier, its value, its type |
| `PS29`, `PS30` | start / end time |
| `nm_isCurrentUser` | marks the device owner (`'true'`) |
| `nm_familyMemberType`, `nm_age` | Family Sharing |
| `nm_imputedBirthday`, `nm_inferredBirthday`, `nm_imputedInferredBirthday` | inferred birthdays |
| `nm_hasDate` | event date (event_graph) |
| `nm_hasVisualIdentifier` | Photos face cluster |
| `nm_associationReason`, `nm_confidence`, `nm_hasConfidence` | provenance and trust |

Class codes: `SB56` entity, `SB104` person, `SB152` place, `SB10`
organization, `SB2` group of humans, `SB144` software, `SB65` event, `SB472`
calendar event, `SB83` concept, `SB60` role; `nm_topic`, `nm_document`,
`nm_pet`, `nm_email`, `nm_payment`, `nm_transaction`, `nm_screenTimeSegment`.
Relationship types: `CS1` (generic), `CS165` employment, `CS13` membership,
`CS22` identifier, `CS38` participation, `CS168` agent affiliation.

Sources feeding the graph: Contacts, Photos, Calendar, Family Sharing, Health
(Medical ID), Mail and Messages via Siri Suggestions, App Intents donations,
installed apps, Screen Time, location.

### 4.2 ontology.db [verified §9]

Tables `class` and `predicate`, each with at least `id` (the code) and
`label`; 8rank also mentions an `intValue` (not present on 27.2, §9.2) (classes run 1 to 185 with gaps).
The same vocabulary ships as `class.json` / `predicate.json`.

### 4.3 Artifacts (derived databases) [verified §9]

| Path (under `IntelligencePlatform/Artifacts/`) | Tables (known) | Purpose |
|---|---|---|
| `entityTagging/entityTagging.db` | `entity_tagging(mdid, mother, father, parent, sibling, partner, child, son, daughter, sister, brother, friend, coworker, family, familyAndFriends, ...)` | Per-person relationship classifier scores, recomputed daily; `mdid` joins to graph subject |
| `siri/remembers/view.db` | `interactions(domain, bundleId, direction, durationSeconds, startDate, remoteDeviceId, ...)`, `entities(type, fields JSON)`, `interactionEntities(interactionRowid, entityRowid)` | Calls and messages Siri logged across apps and devices (metadata only). direction 1 = out, 2 = in |
| `internal/views.db` | `photosObservedAges(entityIdentifier, interactionDate, observedAge)`, `wifiContextEvents(timestamp, behaviorIdentifier)`, `bidirectionalPersonInteractionMechanisms` | Face-age estimates, Wi-Fi joins, how you reach each person |
| `internal/inferred_triples.db` | `languages(subject, predicate, object)` | Inferred language profile |
| `entityRelevance/entityRelevanceInferences.db` | `person_entity_longterm` | Long-term importance ranking of people |
| `**/fullRebuild*` | | Rebuild scratch copies; skipped by macknows |

The remaining ~44 databases are unknown until the snapshot is inventoried.

## 5. Biome (`~/Library/Biome`)

### 5.1 Layout [ref]

```
Biome/
  streams/restricted/<StreamName>/local/<segment>          this device
  streams/restricted/<StreamName>/remote/<deviceId>/<seg>  synced from other devices
  streams/restricted/<StreamName>/tombstone/<segment>      deletions
  streams/public/<StreamName>/...
  sync/sync.db
```

Segment files are named by a number (a creation time) and hold SEGB data.
System streams live under `/private/var/db/biome` (root).

### 5.2 SEGB v1 [ref, implemented]

- 56-byte file header: `uint32 end_of_data_offset`, 48 bytes unknown, magic
  `SEGB` at bytes 52-55.
- Records: 32-byte header `int32 length, int32 state, double ts1, double ts2,
  uint32 crc32, int32 unknown`, then `length` bytes of payload, padded to 8.
- State: 1 Written, 3 Deleted, 4 Unknown/empty.

### 5.3 SEGB v2 [ref, implemented]

- 32-byte header: magic `SEGB`, `int32 entry_count`, `double created`,
  16 bytes padding.
- Entry area: per record `uint32 crc32, int32 unknown`, payload; 4-byte
  aligned. The CRC covers the payload.
- Trailer at end of file: `entry_count` x 16 bytes `int32 end_offset
  (relative to the entry area), int32 state, double timestamp`.
- Parsed with `ccl_segb` (CCL Forensics, MIT).

### 5.4 Payloads

Protobuf without shipped `.proto` files. `applekg.protobuf` decodes the wire
format schema-less (like `protoc --decode_raw`) and records a per-stream
field shape. Per-stream typed decoders come after the inventory shows which
streams hold data. Streams expected from forensic literature (iLEAPP,
mac_apt): `App.InFocus`, `App.Intent`, `App.MenuItem`, `App.WebUsage`,
`Notification.Usage`, `Safari.History`, `Safari.Navigations`,
`Device.Display.Backlight`, `Device.Power.*`, `Device.Wireless.*`,
`Location.Semantic`, `Media.NowPlaying`, `Messages.Read`, `UserFocus.*`,
`ScreenTime.AppUsage`, `Siri.*`, `Text.InputSession`,
`ContextualUnderstanding.PhysicalSocial`. To be confirmed.

### 5.5 sync/sync.db [verified §9]

`DevicePeer(me, name, model, platform, last_sync_date)`, `CKAtom(stream,
...)`, `CKZone`, `SyncSessionLog(start_timestamp, end_timestamp, transport,
reason)`. Shows which streams leave the device (peer-to-peer or iCloud).

## 6. Older and adjacent stores

### 6.1 knowledgeC.db (CoreDuet) [verified §9]

Core Data. Key tables: `ZOBJECT` (events: `ZSTREAMNAME` such as `/app/usage`,
`/app/inFocus`, `/app/webUsage`, `/display/isBacklit`, `/notification/usage`,
`/safari/history`; `ZVALUESTRING`, `ZSTARTDATE`, `ZENDDATE`, `ZCREATIONDATE`,
`ZSTRUCTUREDMETADATA`, `ZSOURCE`), `ZSOURCE` (bundle id, device),
`ZSTRUCTUREDMETADATA` (per-stream extra fields), `ZSYNCPEER`. On recent
macOS releases most streams moved to Biome, so this may be sparse.

### 6.2 interactionC.db [ref, root]

Core Data. `ZINTERACTIONS` (bundle id, direction, start/end dates, sender,
group name), `ZCONTACTS` (identifier, display name, counts, first/last
dates), `Z_1INTERACTIONS` join tables. Feeds "people you talk to".

### 6.3 Suggestions [verified §9]

`~/Library/Suggestions/` holds `snippets.db`, `entities.db`, `queue.db`,
`harvesting.db` (names vary by release): contacts, events and reservations
detected in Mail and Messages. Feeds the graph's Mail/Messages source.

### 6.4 PersonalizationPortrait [verified §9]

`~/Library/PersonalizationPortrait/` (`PPSQLDatabase.db` and others): named
entities, topics and locations learnt from content, with scores and decay.

### 6.5 Siri [verified]

`~/Library/Assistant/` is readable without Full Disk Access. Verified
contents: `SiriAnalytics.db` (table `events`), `LLMCache/NLRouter/index.sql`
(GRDB vector index: `documents`, `observations`, `partitions`, `metadata`,
`attributes`), `CustomVocabulary/`, `SiriVocabulary/`, `SiriReferenceResolution/`,
several state plists and `sync_flag*` markers.

### 6.6 Screen Time [ref]

`RMAdminStore-Local.sqlite` / `RMAdminStore-Cloud.sqlite` (Core Data):
`ZUSAGEBLOCK`, `ZUSAGECATEGORY`, `ZUSAGETIMEDITEM` (bundle id, total seconds),
`ZUSAGECOUNTEDITEM` (pickups, notifications), `ZCOREUSER`, `ZCOREDEVICE`.
Also mirrored in Biome as app-usage streams.

### 6.7 Photos people [verified §9]

`Photos.sqlite` (Core Data): `ZPERSON` (`ZFULLNAME`, `ZDISPLAYNAME`,
`ZFACECOUNT`, `ZPERSONUUID`, `ZTYPE`, `ZPERSONURI` linking to Contacts),
`ZDETECTEDFACE` (`ZPERSONFORFACE`, `ZASSETFORFACE`, age/gender/expression
estimates), `ZASSET`, `ZFACECROP`. Graph facts `nm_hasVisualIdentifier` and
`photosObservedAges` derive from it.

## 7. The applekg PoC

```
tools/sync-apple-stores.sh     copy (needs FDA)           -> data/snapshots/current/<group>/... (updated in place)
applekg inventory              schema-only inventory      -> inventory/<UTC>.{json,md}
applekg peek / peek-stream / peek-set   ≤10 masked rows, records or items (the only way Claude sees values)
applekg ingest                 every reader into DuckDB   -> data/applekg.duckdb (see SCHEMA.md)
applekg graph / applekg segb   quick looks at one store
```

The library (modules and Python API) is described in README.md, and the
master DuckDB schema, table by table, in SCHEMA.md. Typed readers for
graph.db, Biome streams and Sets, interactionC, knowledgeC and Photos load
typed tables; every other SQLite database is mirrored into its own DuckDB
schema; views (`kg_entity`, `kg_edge`, `person_mention`, `app_focus`,
`installed_app`, `indexed_entity`) join the pieces.

## 8. Next steps

1. Name more protobuf fields (`known_fields.py`) for the big Biome streams
   and Sets, from masked samples, and add views for them.
2. A resolved people table: link graph persons, Photos people
   (`md_id`, contact ids), interactionC contacts and entity tags.
3. Snapshot diffing (what the graph learnt or withdrew between two syncs).
4. Screen Time's main store (not reachable in the first sync).

## 9. Findings from the first snapshot

Snapshots `20261221T020024Z` (user stores) and `20261221T020105Z` (system
stores, sudo), macOS 27.2.1 (26B131). Full schema: `inventory/<snapshot>.md`.
Everything below is [verified] from schema, counts and masked samples only.

**What synced.** 52 IntelligencePlatform DBs; Biome: 452 SEGB files over 124
streams plus 86 SQLite DBs; knowledgeC; 6 Suggestions DBs; PPSQLDatabase;
Siri; Photos.sqlite (2.8 GiB, 100 tables); system interactionC.db and 41
system Biome streams. Screen Time gave only 2 plists (no SQLite store was
reachable; RMAdminStore still unverified). Contacts and Calendar not synced.

### 9.1 graph.db

- 30 tables. Live facts: `stable_graph` 33,158 rows, `event_graph` 453;
  `expired_*` 44 / 54. `construction_*`, `entity`, `translated`, `pairs`,
  `matches`, `blocks` are empty pipeline staging tables. FTS5 mirrors exist for
  both fact tables. Also `embeddings` (22), `progress_tokens`, `phase_status`.
- Columns: subject, predicate, relationshipId, relationshipPredicate, object,
  **sources** (an integer bitmask of source pipelines, e.g. 32 = Photos,
  1048576, 268435456), confidence, **sourceDuplicates** (source record key,
  e.g. `phPerson:<uuid>/L0/070`), timestamp (Cocoa seconds).
- `subject` is a signed int64 entity id. A reference to another entity in
  `object` is `md:<int64>` (not `id:`); PoC fixed accordingly.
- Reification as expected: a fact with relationshipId ≠ 0 is repeated once per
  qualifier, with `relationshipPredicate` = `PS1` (relationship class, e.g.
  `CS22`, `CS166`, `CS168`), `nm_confidence`, `nm_associationReason`, etc.
- Classes in use: person 3,000 (almost all from Photos face clusters), software
  585, organization 44, group of humans 5, place 3.
- Top predicates: identifier (PS72) 8,943, has visual identifier 8,928, same as
  (PS102) 3,641, is a 3,637, person type / photos detection type 2,976 each,
  name 654, bundle id 585, published by 327. Rare but rich: has association
  PS598 (15), group includes individual PS753 (28), has contact information
  PS520 (67), first/family name, age, family member type (4 each), is current
  user (1).
- Takeaway: on this Mac the graph is dominated by Photos people with no name;
  named people come from contacts and family. Joining via `PS102 same as`
  (`phPerson:`, contact ids) is how to reach the source records.

### 9.2 ontology.db

Tables `class` (181), `predicate` (278, with maxCount), `inheritance` (173),
`predicate_domain` (7,497), `predicate_range` (282), `relationship_type` (32),
`version`. There is no `intValue` column.

### 9.3 IntelligencePlatform Artifacts

Every view ships with a `-fullRebuild` twin (nearly empty). The populated ones:
`siri/remembers/view.db` 136k rows, `internal/views.db` 47 tables / 105k,
`siri/defaultResolverInteractions/view.db` 75k, `visualIdentifier` 67k,
`photosAutonaming` 67k, `ecr/euclid/index.sql` 49k, `lifeEvent/lifeEventView`
33k, `globalKnowledge.db` 25k, `keyvalue.db` 8.5k, `features.db` 4.3k,
`behaviors.db` 22 tables / 3.5k, `entityTagging` 3k, `aliases.db` 1.9k,
`futureLifeEvent` 18. people, firstPartyTopics, appleMusicEvent, donation and
sourceConfidence are empty.

### 9.4 Biome

- **Streams (SEGB)**: 124. Largest live: App.InFocus (210k written),
  Media.NowPlaying (101k), GenerativeModels instrumentation (92k),
  Lighthouse.Ledger.* (~57k), Siri.Remembers.MessageHistory (26k),
  ScreenTime.AppUsage (10k), Device.Wireless.Bluetooth (8k), App.WebUsage
  (7k), Siri.Remembers.AssistantSuggestions/InteractionHistory/AudioHistory/
  CallHistory (1–6k each). Content-harvesting streams (SafariPageView,
  NotesContent, RemindersContent, MessagesContent, ProactiveHarvesting.*) are
  almost all tombstoned. Every written record decoded as protobuf.
- **Sets (new, not in the references)**: `Biome/sets/Default/<Set>[/sourceIdentifier=<bundle>]/Database/Set.db`,
  SQLite with `content`, `content_provenance`, `metacontent`,
  `metacontent_field`, `metacontent_provenance`, `device`, `keyvalue`.
  `App.Intents.IndexedEntity` per app is the big one (Mail 531k, Safari 462k,
  Photos 400k, Podcasts 207k, Messages 62k, Reminders 23k, Music 17k), plus
  `Cascade.CachedDocument`, `TextUnderstanding.Extracted.{Event,Flight,HotelReservation,RestaurantReservation,DeliveryTracking,Location,IdentificationDocument}`,
  `Contacts.Contact`, `Calendar.Event`, `HomeKit.Home`, `FindMy.Device`,
  `ASR.RankedEntityTerm` (Siri vocabulary per type), `App.Shortcut.Phrase`,
  `Siri.Transcript.{Turn,Conversation}`, `Photos.PetRelationship`,
  `Podcasts.Podcast`, `App.InstalledApp`. This is the richest unread source.
- **databases/**: `IntelligencePlatform.Entity.sqlite3` (typed entity tables:
  Person, Location, FlightReservations, HolidayEvent, SportsTeams, software,
  with FTS), `Games.RecentlyPlayed`, telemetry indexes.
- **sync.db**: DevicePeer 15, CKAtom 67k, CRDTLocation 1.9k,
  AtomMergedLog 2.9k, SyncSessionLog 45, CKRecord 107.
- **iPhone records**: present among the `remote/` records, confirmed by Mike
  on 2026-12-21 with `tools/check_iphone_data.py`. The stream counts above
  include records from other devices. The per-stream iPhone counts are not
  recorded here.

### 9.5 Other stores

- **knowledgeC.db** (user): still live; ZOBJECT 10k, ZSOURCE 1.6k,
  ZSTRUCTUREDMETADATA 2.2k, ZSYNCPEER 26.
- **interactionC.db** (system, `/private/var/db/CoreDuet/People`):
  ZINTERACTIONS 4,718, ZCONTACTS 81, recipients link 8,815, ZKEYWORDS 7.
- **Suggestions**: `entities.db` 43 tables / 890 rows, `snippets.db`,
  Summarization and SmartReplies pipeline DBs.
- **PersonalizationPortrait**: `PPSQLDatabase.db` 15 tables / 44k rows.
- **Siri**: SiriAnalytics.db (985 events), vocabulary FTS, NLRouter cache.
- **Photos.sqlite**: 18.6M rows across 100 tables; not ingested yet.

### 9.6 Parser gaps found

- Some Biome paths don't match `streams/<vis>/<Stream>/<origin>`: a few
  streams appear as `local` with visibility `rankedSocialHighlights` or
  `portraitFeedback` (PersonalizationPortrait-style layouts). `segb.locate`
  needs a fallback for these.
- One SEGB record raised a ValueError (Device.Wireless.Bluetooth); it is
  counted, not fatal.
- Ingest only covers graph.db and SEGB streams. Biome Sets, the Entity
  database and interactionC are the next readers to add.

## References

- macknows (Swift reader, macOS 26/27): https://github.com/sethhorsley/macknows
- Anatomy of Apple's Personal Knowledge Graph (8rank): https://8rank.ai/game/apple-intelligence-personal-knowledge-graph
- ccl-segb (SEGB v1/v2 parser): https://github.com/cclgroupltd/ccl-segb
- iLEAPP: https://github.com/abrignoni/iLEAPP
- mac_apt: https://github.com/ydkhatri/mac_apt
- Cellebrite, "Understanding and decoding the newest iOS SEGB format"
