# What the store holds, and what that means for privacy

`data/applekg.duckdb` combines copies of Apple's on-device stores into one
file. This document says what each table holds and what someone could learn
from it. It was written from the schema and the code, without reading any
stored data, so it describes what a table can hold, not what yours does.

The same text is stored in DuckDB as a comment on every table and view:

```sql
SELECT schema_name, table_name, comment FROM duckdb_tables();
SELECT view_name, comment FROM duckdb_views() WHERE NOT internal;
```

The build writes the comments from `src/applekg/table_docs.py`. Change the
wording there and here together; `tests/test_table_docs.py` checks that they
match.

## The main points

- **The store is more sensitive than any one source.** Apple keeps these
  stores apart and protects them with Full Disk Access. Here they are in one
  file, already decoded and searchable, and that protection does not apply:
  any program running as you can read it.
- **Much of it is about other people.** Contacts, attendees, correspondents
  and people in photos did not agree to be in it.
- **Deleted things can still be here.** Expired graph facts, deleted Biome Set
  items, and hidden and trashed photo records are kept.
- **Some of it is inference.** Relationships, ages, genders, interests and
  relevance scores are Apple's guesses and can be wrong.
- **The same data is stored several times.** Contacts and Calendar are in the
  typed tables, in the mirrored `contacts_*` and `calendar_*` schemas, in
  `search_doc` and in the search index. Deleting rows from one place leaves
  the others. To remove something, delete it at the source, sync, and rebuild
  the store from an empty file.

## Sensitivity levels

| level | meaning |
|---|---|
| Low | Reference data or housekeeping. |
| Moderate | Reveals devices, apps or timing, but little content. |
| High | Shows habits, interests or activity in detail, or has not been reviewed. |
| Very high | Identifies people, or holds locations, communications or personal content. |

A table with no personal values can still matter when joined to others, so
treat the whole file at the highest level.

## Main tables and views

### Catalogue

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `applekg_meta` | Key/value settings of the store itself, such as the schema version. | Low | No personal data. |
| `snapshot` | One row per ingested copy of the Apple stores: when it was made, macOS version, hardware model, sync groups. | Low | Identifies the Mac model and OS build, and when it was synced. |
| `source_file` | One row per file in the snapshot: group, path, size, modification time, detected kind. | Moderate | No file contents, but paths can hold account and device identifiers and app names, and times show activity. |
| `mirror_table` | Catalogue of the SQLite tables copied into their own schemas, with row counts and the reason for any skipped. | Moderate | No row values, but paths can hold account identifiers and counts hint at how features are used. |

### Knowledge graph

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `kg_fact` | Every fact in Apple's personal knowledge graph (graph.db), current and expired: subject, predicate, object, confidence, source. | Very high | Names, contact details, relationships, events and links between them, about the owner and other people. Some facts are Apple's inferences and may be wrong. Expired facts stay after Apple has withdrawn them. |
| `kg_label` | Apple's ontology: readable labels for predicate and class codes. | Low | Apple's vocabulary, not facts about anyone. |
| `kg_entity` | View: one row per knowledge-graph entity with its class and name. | Very high | Lists the people, places and organisations Apple associates with the owner, and marks which entity is the owner. |
| `kg_edge` | View: one row per relationship in the knowledge graph, with its qualifiers as JSON. | Very high | States or infers how people and things are connected, including family, employer and contact details. |

### Biome

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `biome_record` | Every record of the Biome event streams, and of the Suggestions and Portrait streams in the same format: stream, device, time, raw payload, decoded JSON. | Very high | A time-stamped log of device use. Streams cover apps, web browsing, media, Wi-Fi and Bluetooth, notifications, Siri, and content from Messages, Mail, Notes and Reminders. Remote records come from the owner's other devices. The raw payload can hold data the decoded column does not show. |
| `biome_set_item` | Every item in the Biome Sets (Set.db): Apple's index of app content and extracted entities, with write and delete times. | Very high | Indexed items from apps such as Mail, Messages, Safari and Photos, plus contacts, calendar events, Siri transcripts, travel bookings, deliveries and identity documents extracted from text or photos. Rows with deleted_at set describe items that were deleted. |
| `biome_set_state` | Bookkeeping key/value pairs from each Set.db, such as the last change date. | Low | Mostly timestamps. The set names show which apps are indexed. |
| `app_focus` | View: each time an app came to the front or left it, from Biome App.InFocus. | High | A detailed record of which apps are used and when, including waking and working hours. |
| `installed_app` | View: installed and removed apps with name and version, from Biome App.InstalledApp. | Moderate | Apps can reveal health, finance, dating, religious or political interests. |
| `indexed_entity` | View: app content indexed for Apple Intelligence, by app, from Biome App.Intents.IndexedEntity. | Very high | Can hold content from Mail, Messages, Safari, Photos and other apps, including items since deleted. |

### People and communication

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `interaction` | One row per communication or share recorded by CoreDuet (interactionC.db): app, direction, time, account, group name, sender and recipients. | Very high | Shows who the owner communicates with, when and through which app. It has no message body column, but group names, keywords and content URLs can reveal the subject. |
| `interaction_contact` | One row per person or handle seen in interactions: identifier, name, message counts, first and last dates. | Very high | Phone numbers, e-mail addresses and names of other people, with how often and how recently they were in touch. |
| `contact` | One row per Contacts card, from every account: names, organisation, job, birthday, e-mails, phones, groups, and a JSON of addresses, URLs, related names and social profiles. | Very high | Directly identifies other people, including home addresses, birthdays and family links. is_me marks the owner's own card. |
| `person_mention` | View: people from the graph, Photos, interactions and Contacts in one list. | Very high | Brings the sources of identity together, which makes it easy to link a face, a phone number and a name. |

### Activity and calendar

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `kc_event` | Events from knowledgeC.db: stream, start and end, value, app, and source and metadata JSON. | High | A timeline of app use and device state that shows daily routine. Metadata can include titles, URLs and identifiers. |
| `calendar_event` | One row per calendar event or reminder: summary, description, times, calendar, location, conference link, organiser, attendees. | Very high | Past and future plans, places and the names and addresses of attendees. Free text can mention health, finance, religion or work matters, and conference links or descriptions can contain meeting passcodes. |
| `calendar_occurrence` | Start and end of each cached occurrence of a repeating event. | Moderate | Times only, but they show routine, and event_pk links to the full event. |
| `calendar_entry` | View: every dated appearance of a calendar event, repeating events expanded. | High | A readable diary with summaries and locations. |

### Photos

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `photo_person` | One row per person Photos has recognised: name, face count, estimated age and gender type, links to Contacts and the graph. | Very high | Identifies people by face, often without their knowledge and possibly including children. Age and gender are Apple's estimates. No face images or face prints are stored in this table. |
| `photo_face` | One row per detected face: which person, which photo, estimated age and gender type, quality. | High | Records who appears in which photo. Joined to photo_person and photo_asset it shows who was where and when. No face images or face prints. |
| `photo_asset` | One row per photo or video: created and added times, coordinates, kind, favourite, hidden and trashed flags, filename. | Very high | Exact coordinates and times form a location history that can reveal home, work and travel. Hidden and trashed items are included and flagged. No image data. |
| `photo_moment` | Photos' groupings by time and place: start, end, title, subtitle, coordinates, photo count. | High | A summary of places visited and when, with place names. |

### Search

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| `search_doc` | One searchable document per item, built from the typed tables: title, time, all text found in the item, and its structured values. | Very high | Copies text from Contacts, Calendar, Photos, interactions, the graph and Biome into one place, so it is as sensitive as all of them together. Deleting a row from a source table does not remove its copy here. |

## Mirrored databases

Every other SQLite database is copied table by table into its own schema.
`SELECT * FROM mirror_table` lists them all. Each mirrored table gets the
comment of the longest schema prefix below that matches it, unless it is
listed under "Tables that differ". A table that matches nothing is marked
High and "not reviewed".

### By schema

| schema prefix | holds | sensitivity | privacy implications |
|---|---|---|---|
| `ip_` | IntelligencePlatform databases not described separately. | High | Not reviewed one by one. Assume facts or inferences about the owner and other people. |
| `ip_ontology` | Apple's ontology: classes, predicates, inheritance, domains and ranges. | Low | Apple's vocabulary, not facts about anyone. |
| `ip_globalknowledge` | Apple's general knowledge graph, with cached lookups. | Moderate | The static tables are Apple's reference data. The live cache can show what was looked up. |
| `ip_aliases` | Alternative names for public entities, by language. | Low | Apple's reference data. |
| `ip_views` | Scheduling and state of the jobs that build Apple's derived views. | Low | Processing state and timestamps. |
| `ip_state` | Progress of graph-building tasks. | Low | Processing state. |
| `ip_keyvalue` | Key/value store used by IntelligencePlatform components. | High | Values are unlabelled and not reviewed, so they may hold personal features. |
| `ip_eventlog` | IntelligencePlatform event log with payloads. | High | Payloads are not reviewed and may hold personal content. |
| `ip_feedbacklog` | Feedback on Apple Intelligence results, by app. | Moderate | Shows reactions to suggestions and which app they were in. |
| `ip_behaviors` | Behaviour events and histograms: app launches, Bluetooth, Focus modes, places, interactions with people. | Very high | A model of the owner's habits, including who they contact and when. |
| `ip_artifacts_` | Views that Apple derives from the knowledge graph. | High | Facts or inferences about the owner and other people. |
| `ip_artifacts_internal_views` | Derived graph views: people, apps, events, aliases, handles, and interaction, place and Wi-Fi histories. | Very high | Links people to handles, faces, contact patterns and observed ages. |
| `ip_artifacts_entitytagging` | Relationship tags per person: parent, partner, friend, co-worker and others. | Very high | Apple's inferences about personal relationships, which can be wrong and concern other people. |
| `ip_artifacts_entityrelevance` | How relevant or important each person or place is to the owner. | Very high | Ranks relationships, and flags favourites, emergency contacts and iCloud family members. |
| `ip_artifacts_visualidentifier` | Graph facts about people recognised in photos. | Very high | Links faces in photos to identities. |
| `ip_artifacts_photosautonaming` | Graph facts used to suggest names for people in photos. | Very high | Links faces in photos to names. |
| `ip_artifacts_people` | Graph facts about people. | Very high | Names, contact details and relationships. |
| `ip_artifacts_ecr` | Entity resolution: names, aliases, contact links and embeddings used to match mentions to people and places. | Very high | Names and nicknames of other people. Embeddings can encode personal text. |
| `ip_artifacts_siri_remembers` | Siri's log of calls, messages, media and other app interactions, with the entities involved. | Very high | Shows who was contacted, what was played or done, and when, including on other devices. |
| `ip_artifacts_siri_defaultresolver` | Past choices Siri uses to pick an app or contact. | High | A history of actions, apps and devices. |
| `ip_artifacts_lifeevent` | Graph facts about past life events. | Very high | Can describe trips, visits, photos and occasions with people and places. |
| `ip_artifacts_futurelifeevent` | Graph facts about upcoming events. | Very high | Future plans, which can show when a home will be empty. |
| `ip_artifacts_applemusicevent` | Graph facts about Apple Music listening. | Moderate | Listening history and taste. |
| `ip_artifacts_firstpartytopics` | Topic scores from Apple app content. | High | Inferred interests, which can include sensitive subjects. |
| `ip_artifacts_feature` | Computed features about entities, including locations. | High | Inferred attributes of people and places. |
| `ip_artifacts_confidenceservice` | Confidence weights per data source. | Low | Model settings. |
| `biome_` | Biome support databases not described separately. | High | Not reviewed one by one. Assume device activity or content. |
| `biome_sys_` | System-level Biome databases, readable only by root. | High | Not reviewed one by one. Assume device activity. |
| `biome_databases_intelligenceplatform_entity` | Typed entities: people, locations, flights, holidays, sports teams, software. | Very high | Names, dates of birth, addresses and travel. The holiday and team lists are mostly reference data. |
| `biome_databases_intelligenceflow` | Indexes over Apple Intelligence session and transcript streams. | Moderate | Session identifiers and dates, not the transcripts. |
| `biome_databases_games_recentlyplayed` | Recently focused games and apps with last-used times. | Moderate | App use. |
| `biome_databases_siri_postsiriengagement` | Indexes over what happened after Siri requests. | Moderate | Session identifiers and dates. |
| `biome_sync` | Biome's iCloud sync state: peer devices, sync sessions, record positions. | High | Names, models and identifiers of the owner's devices, and when each last synced. |
| `biome_flexiblestorage` | Registered Biome client databases. | Low | Names of client apps and paths. |
| `sugg_` | Siri Suggestions databases not described separately. | High | Not reviewed one by one. Assume content from Mail, Messages or notifications. |
| `sugg_entities` | Contacts, events, places, reminders and links that Siri Suggestions found in Mail and Messages. | Very high | Phone numbers, addresses, e-mail subjects and senders, URLs and identity links, much of it about people who are not in Contacts. |
| `sugg_snippets` | Text snippets behind suggestions. | Very high | Excerpts of e-mail and message text. |
| `sugg_harvesting` | Queues for notification summaries and smart replies. | Very high | Can hold notification titles, senders and text while they wait to be processed. |
| `sugg_training` | Training sessions for on-device suggestion models. | Moderate | Usage features and item identifiers. |
| `sugg_mifeaturestore` | Mail Intelligence features: signature statistics and nickname-to-address mappings. | High | Names and e-mail addresses of correspondents. |
| `portrait_` | PersonalizationPortrait: named entities, topics, locations and contact handles found in the owner's content, with sources. | Very high | A profile of interests, places and correspondents, including sentiment scores. |
| `siri_` | Siri databases not described separately. | High | Not reviewed one by one. Assume requests or vocabulary. |
| `siri_sirianalytics` | Siri analytics events waiting for or after delivery. | High | Request times and assistant identifiers. The event data is binary and not reviewed. |
| `siri_sirireferenceresolution` | Things recently on screen or mentioned, that Siri can refer back to. | Very high | Can hold on-screen content from any app. |
| `siri_sirivocabulary` | Personal vocabulary Siri uses to recognise speech. | High | Names of contacts, apps and other personal terms. |
| `siri_llmcache` | Cache used to route Siri requests, with embeddings. | High | Can hold past requests or embeddings of them. |
| `contacts_` | Direct copy of the Contacts databases, one schema per account. | Very high | Everything in the contact table and more, including notes, change history and deleted-record logs. Removing rows from contact does not remove them here. |
| `calendar_` | Direct copy of the Calendar database. | Very high | Everything in calendar_event and more, including attachments' names, alarms, participants and change history. Removing rows from calendar_event does not remove them here. |
| `kc_` | CoreDuet databases beside knowledgeC.db. | High | Not reviewed one by one. Assume device activity. |
| `coreduet_` | System CoreDuet databases beside interactionC.db, readable only by root. | High | Not reviewed one by one. Assume device activity and contacts. |
| `screentime_` | Screen Time databases. | High | App and website use, possibly for family members too. |
| `photos_` | Photos databases beside Photos.sqlite. | High | Not reviewed one by one. Assume people, places and image analysis. |
| `fts_main_search_doc` | DuckDB's full-text index over search_doc: words, documents and positions. | Very high | Every indexed word is stored in readable form, including names and addresses. It changes only when the index is rebuilt, so words from deleted rows remain until then. |

### Tables that differ from the rest of their schema

| table | holds | sensitivity | privacy implications |
|---|---|---|---|
| any schema: `integrityCheck`, `grdb_migrations`, `Z_METADATA`, `Z_MODELCACHE`, `Z_PRIMARYKEY` | Database housekeeping: versions, migrations or key counters. | Low | No personal content expected. |
| `contacts_*`: `ZABCDNOTE` | Free-text notes on Contacts cards. | Very high | Whatever the owner wrote about other people. Not present in the contact table. |
| `contacts_*`: `ZABCDPOSTALADDRESS` | Postal addresses on Contacts cards. | Very high | Home and work addresses of other people. |
| `calendar_*`: `Identity`, `Participant` | Organisers and attendees of calendar events. | Very high | Names, e-mail addresses and phone numbers of other people. |
| `calendar_*`: `Location` | Places attached to calendar events: title, address, coordinates. | Very high | Where the owner has been or will be. |
| `biome_databases_intelligenceplatform_entity*`: `HolidayEvent`, `SportsTeams` | Reference list of holidays or sports teams. | Low | Mostly Apple's public reference data. |
| `biome_sync*`: `DevicePeer` | Devices that sync Biome data with this Mac: identifiers, name, model, platform, last sync. | High | Identifies the owner's devices. Device names often contain a person's name. |
| `sugg_entities*`: `emailMetadata` | Metadata of e-mails that suggestions were taken from. | Very high | Senders, times and tags of received mail. |
| `sugg_entities*`: `identity*` | People as Suggestions has pieced them together from messages: names, phones, e-mails, links. | Very high | Identity records for other people, many of them not in Contacts. |
| `portrait_*`: `loc_records*` | Places mentioned in the owner's content: coordinates, street, nearby points of interest. | Very high | Places of interest, possibly including homes and medical or religious sites. |
| `portrait_*`: `tp_records*` | Topics found in the owner's content, with scores and sentiment. | Very high | Inferred interests and attitudes, which can include sensitive subjects. |
| `portrait_*`: `cn_*`, `significant_contacts` | Contact handles found in the owner's content. | Very high | Phone numbers and e-mail addresses of other people. |

## Handling the store

- Keep `data/` out of git, cloud-synced folders and shared backups. It is
  git-ignored and created with mode 700. The DuckDB file itself is not
  encrypted, so it relies on disk encryption such as FileVault.
- Use the mock store (`just view-mock`) for screenshots, demos and bug reports.
- Before sharing a query result, check it for other people's names, handles,
  coordinates and free text. Removing names is not enough: times and places
  can identify someone.
- `data/snapshots/`, `data/work/` and `data/backups/` hold the original
  databases. Deleting the DuckDB file does not remove them.
- The rules for Claude's access are in `RUNBOOK.md`, section 3.
