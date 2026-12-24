"""What each master-store table holds and how sensitive it is, as DuckDB comments.

The build writes these with ``COMMENT ON`` whenever it creates a table:
``store.connect`` for the typed tables and views, ``mirror`` for mirrored
tables, ``search.build_index`` for the full-text index. ``applekg comment``
adds them to a store that already exists. docs/DATA_PRIVACY.md is the
readable version; tests/test_table_docs.py checks that the two agree.

The text lives here and not in schema.sql because the store is dropped and
rebuilt whenever schema.sql changes, and rewording a comment should not do that.

Descriptions must never contain values from the store, only schema facts.
"""

from __future__ import annotations

import re
from typing import NamedTuple

LEVELS = ("Low", "Moderate", "High", "Very high")


class Doc(NamedTuple):
    contents: str
    level: str
    privacy: str

    def comment(self) -> str:
        return f"{self.contents} Privacy ({self.level}): {self.privacy}"


# ------------------------------------------- typed tables and views (main) --
TABLES: dict[str, Doc] = {
    "applekg_meta": Doc(
        "Key/value settings of the store itself, such as the schema version.", "Low",
        "No personal data."),
    "snapshot": Doc(
        "One row per ingested copy of the Apple stores: when it was made, macOS version, hardware model, sync groups.",
        "Low", "Identifies the Mac model and OS build, and when it was synced."),
    "source_file": Doc(
        "One row per file in the snapshot: group, path, size, modification time, detected kind.", "Moderate",
        "No file contents, but paths can hold account and device identifiers and app names, and times show activity."),
    "mirror_table": Doc(
        "Catalogue of the SQLite tables copied into their own schemas, with row counts and the reason for any skipped.",
        "Moderate", "No row values, but paths can hold account identifiers and counts hint at how features are used."),
    "kg_label": Doc(
        "Apple's ontology: readable labels for predicate and class codes.", "Low",
        "Apple's vocabulary, not facts about anyone."),
    "kg_fact": Doc(
        "Every fact in Apple's personal knowledge graph (graph.db), current and expired: subject, predicate, object, "
        "confidence, source.", "Very high",
        "Names, contact details, relationships, events and links between them, about the owner and other people. "
        "Some facts are Apple's inferences and may be wrong. Expired facts stay after Apple has withdrawn them."),
    "biome_record": Doc(
        "Every record of the Biome event streams, and of the Suggestions and Portrait streams in the same format: "
        "stream, device, time, raw payload, decoded JSON.", "Very high",
        "A time-stamped log of device use. Streams cover apps, web browsing, media, Wi-Fi and Bluetooth, notifications, "
        "Siri, and content from Messages, Mail, Notes and Reminders. Remote records come from the owner's other "
        "devices. The raw payload can hold data the decoded column does not show."),
    "biome_set_item": Doc(
        "Every item in the Biome Sets (Set.db): Apple's index of app content and extracted entities, with write and "
        "delete times.", "Very high",
        "Indexed items from apps such as Mail, Messages, Safari and Photos, plus contacts, calendar events, Siri "
        "transcripts, travel bookings, deliveries and identity documents extracted from text or photos. Rows with "
        "deleted_at set describe items that were deleted."),
    "biome_set_state": Doc(
        "Bookkeeping key/value pairs from each Set.db, such as the last change date.", "Low",
        "Mostly timestamps. The set names show which apps are indexed."),
    "interaction": Doc(
        "One row per communication or share recorded by CoreDuet (interactionC.db): app, direction, time, account, "
        "group name, sender and recipients.", "Very high",
        "Shows who the owner communicates with, when and through which app. It has no message body column, but group "
        "names, keywords and content URLs can reveal the subject."),
    "interaction_contact": Doc(
        "One row per person or handle seen in interactions: identifier, name, message counts, first and last dates.",
        "Very high",
        "Phone numbers, e-mail addresses and names of other people, with how often and how recently they were in touch."),
    "kc_event": Doc(
        "Events from knowledgeC.db: stream, start and end, value, app, and source and metadata JSON.", "High",
        "A timeline of app use and device state that shows daily routine. Metadata can include titles, URLs and "
        "identifiers."),
    "photo_person": Doc(
        "One row per person Photos has recognised: name, face count, estimated age and gender type, links to Contacts "
        "and the graph.", "Very high",
        "Identifies people by face, often without their knowledge and possibly including children. Age and gender are "
        "Apple's estimates. No face images or face prints are stored in this table."),
    "photo_face": Doc(
        "One row per detected face: which person, which photo, estimated age and gender type, quality.", "High",
        "Records who appears in which photo. Joined to photo_person and photo_asset it shows who was where and when. "
        "No face images or face prints."),
    "photo_asset": Doc(
        "One row per photo or video: created and added times, coordinates, kind, favourite, hidden and trashed flags, "
        "filename.", "Very high",
        "Exact coordinates and times form a location history that can reveal home, work and travel. Hidden and "
        "trashed items are included and flagged. No image data."),
    "photo_moment": Doc(
        "Photos' groupings by time and place: start, end, title, subtitle, coordinates, photo count.", "High",
        "A summary of places visited and when, with place names."),
    "contact": Doc(
        "One row per Contacts card, from every account: names, organisation, job, birthday, e-mails, phones, groups, and "
        "a JSON of addresses, URLs, related names and social profiles.", "Very high",
        "Directly identifies other people, including home addresses, birthdays and family links. is_me marks the "
        "owner's own card."),
    "calendar_event": Doc(
        "One row per calendar event or reminder: summary, description, times, calendar, location, conference link, "
        "organiser, attendees.", "Very high",
        "Past and future plans, places and the names and addresses of attendees. Free text can mention health, "
        "finance, religion or work matters, and conference links or descriptions can contain meeting passcodes."),
    "calendar_occurrence": Doc(
        "Start and end of each cached occurrence of a repeating event.", "Moderate",
        "Times only, but they show routine, and event_pk links to the full event."),
    "search_doc": Doc(
        "One searchable document per item, built from the typed tables: title, time, all text found in the item, and "
        "its structured values.", "Very high",
        "Copies text from Contacts, Calendar, Photos, interactions, the graph and Biome into one place, so it is as "
        "sensitive as all of them together. Deleting a row from a source table does not remove its copy here."),
    "calendar_entry": Doc(
        "View: every dated appearance of a calendar event, repeating events expanded.", "High",
        "A readable diary with summaries and locations."),
    "kg_entity": Doc(
        "View: one row per knowledge-graph entity with its class and name.", "Very high",
        "Lists the people, places and organisations Apple associates with the owner, and marks which entity is the "
        "owner."),
    "kg_edge": Doc(
        "View: one row per relationship in the knowledge graph, with its qualifiers as JSON.", "Very high",
        "States or infers how people and things are connected, including family, employer and contact details."),
    "person_mention": Doc(
        "View: people from the graph, Photos, interactions and Contacts in one list.", "Very high",
        "Brings the sources of identity together, which makes it easy to link a face, a phone number and a name."),
    "app_focus": Doc(
        "View: each time an app came to the front or left it, from Biome App.InFocus.", "High",
        "A detailed record of which apps are used and when, including waking and working hours."),
    "installed_app": Doc(
        "View: installed and removed apps with name and version, from Biome App.InstalledApp.", "Moderate",
        "Apps can reveal health, finance, dating, religious or political interests."),
    "indexed_entity": Doc(
        "View: app content indexed for Apple Intelligence, by app, from Biome App.Intents.IndexedEntity.", "Very high",
        "Can hold content from Mail, Messages, Safari, Photos and other apps, including items since deleted."),
}

# ---------------------------------------------------------- mirrored schemas --
# Schema name prefix -> Doc. The longest matching prefix wins, so a broad entry
# such as "ip_" catches databases Apple adds later.
SCHEMAS: dict[str, Doc] = {
    "ip_": Doc(
        "IntelligencePlatform databases not described separately.", "High",
        "Not reviewed one by one. Assume facts or inferences about the owner and other people."),
    "ip_ontology": Doc(
        "Apple's ontology: classes, predicates, inheritance, domains and ranges.", "Low",
        "Apple's vocabulary, not facts about anyone."),
    "ip_globalknowledge": Doc(
        "Apple's general knowledge graph, with cached lookups.", "Moderate",
        "The static tables are Apple's reference data. The live cache can show what was looked up."),
    "ip_aliases": Doc("Alternative names for public entities, by language.", "Low", "Apple's reference data."),
    "ip_views": Doc(
        "Scheduling and state of the jobs that build Apple's derived views.", "Low", "Processing state and timestamps."),
    "ip_state": Doc("Progress of graph-building tasks.", "Low", "Processing state."),
    "ip_keyvalue": Doc(
        "Key/value store used by IntelligencePlatform components.", "High",
        "Values are unlabelled and not reviewed, so they may hold personal features."),
    "ip_eventlog": Doc(
        "IntelligencePlatform event log with payloads.", "High", "Payloads are not reviewed and may hold personal content."),
    "ip_feedbacklog": Doc(
        "Feedback on Apple Intelligence results, by app.", "Moderate", "Shows reactions to suggestions and which app they were in."),
    "ip_behaviors": Doc(
        "Behaviour events and histograms: app launches, Bluetooth, Focus modes, places, interactions with people.",
        "Very high", "A model of the owner's habits, including who they contact and when."),
    "ip_artifacts_": Doc(
        "Views that Apple derives from the knowledge graph.", "High",
        "Facts or inferences about the owner and other people."),
    "ip_artifacts_internal_views": Doc(
        "Derived graph views: people, apps, events, aliases, handles, and interaction, place and Wi-Fi histories.",
        "Very high", "Links people to handles, faces, contact patterns and observed ages."),
    "ip_artifacts_entitytagging": Doc(
        "Relationship tags per person: parent, partner, friend, co-worker and others.", "Very high",
        "Apple's inferences about personal relationships, which can be wrong and concern other people."),
    "ip_artifacts_entityrelevance": Doc(
        "How relevant or important each person or place is to the owner.", "Very high",
        "Ranks relationships, and flags favourites, emergency contacts and iCloud family members."),
    "ip_artifacts_visualidentifier": Doc(
        "Graph facts about people recognised in photos.", "Very high", "Links faces in photos to identities."),
    "ip_artifacts_photosautonaming": Doc(
        "Graph facts used to suggest names for people in photos.", "Very high", "Links faces in photos to names."),
    "ip_artifacts_people": Doc("Graph facts about people.", "Very high", "Names, contact details and relationships."),
    "ip_artifacts_ecr": Doc(
        "Entity resolution: names, aliases, contact links and embeddings used to match mentions to people and places.",
        "Very high", "Names and nicknames of other people. Embeddings can encode personal text."),
    "ip_artifacts_siri_remembers": Doc(
        "Siri's log of calls, messages, media and other app interactions, with the entities involved.", "Very high",
        "Shows who was contacted, what was played or done, and when, including on other devices."),
    "ip_artifacts_siri_defaultresolver": Doc(
        "Past choices Siri uses to pick an app or contact.", "High", "A history of actions, apps and devices."),
    "ip_artifacts_lifeevent": Doc(
        "Graph facts about past life events.", "Very high", "Can describe trips, visits, photos and occasions with people and places."),
    "ip_artifacts_futurelifeevent": Doc(
        "Graph facts about upcoming events.", "Very high", "Future plans, which can show when a home will be empty."),
    "ip_artifacts_applemusicevent": Doc(
        "Graph facts about Apple Music listening.", "Moderate", "Listening history and taste."),
    "ip_artifacts_firstpartytopics": Doc(
        "Topic scores from Apple app content.", "High", "Inferred interests, which can include sensitive subjects."),
    "ip_artifacts_feature": Doc(
        "Computed features about entities, including locations.", "High", "Inferred attributes of people and places."),
    "ip_artifacts_confidenceservice": Doc("Confidence weights per data source.", "Low", "Model settings."),
    "biome_": Doc(
        "Biome support databases not described separately.", "High",
        "Not reviewed one by one. Assume device activity or content."),
    "biome_sys_": Doc(
        "System-level Biome databases, readable only by root.", "High",
        "Not reviewed one by one. Assume device activity."),
    "biome_databases_intelligenceplatform_entity": Doc(
        "Typed entities: people, locations, flights, holidays, sports teams, software.", "Very high",
        "Names, dates of birth, addresses and travel. The holiday and team lists are mostly reference data."),
    "biome_databases_intelligenceflow": Doc(
        "Indexes over Apple Intelligence session and transcript streams.", "Moderate",
        "Session identifiers and dates, not the transcripts."),
    "biome_databases_games_recentlyplayed": Doc(
        "Recently focused games and apps with last-used times.", "Moderate", "App use."),
    "biome_databases_siri_postsiriengagement": Doc(
        "Indexes over what happened after Siri requests.", "Moderate", "Session identifiers and dates."),
    "biome_sync": Doc(
        "Biome's iCloud sync state: peer devices, sync sessions, record positions.", "High",
        "Names, models and identifiers of the owner's devices, and when each last synced."),
    "biome_flexiblestorage": Doc("Registered Biome client databases.", "Low", "Names of client apps and paths."),
    "sugg_": Doc(
        "Siri Suggestions databases not described separately.", "High",
        "Not reviewed one by one. Assume content from Mail, Messages or notifications."),
    "sugg_entities": Doc(
        "Contacts, events, places, reminders and links that Siri Suggestions found in Mail and Messages.", "Very high",
        "Phone numbers, addresses, e-mail subjects and senders, URLs and identity links, much of it about people who "
        "are not in Contacts."),
    "sugg_snippets": Doc("Text snippets behind suggestions.", "Very high", "Excerpts of e-mail and message text."),
    "sugg_harvesting": Doc(
        "Queues for notification summaries and smart replies.", "Very high",
        "Can hold notification titles, senders and text while they wait to be processed."),
    "sugg_training": Doc(
        "Training sessions for on-device suggestion models.", "Moderate", "Usage features and item identifiers."),
    "sugg_mifeaturestore": Doc(
        "Mail Intelligence features: signature statistics and nickname-to-address mappings.", "High",
        "Names and e-mail addresses of correspondents."),
    "portrait_": Doc(
        "PersonalizationPortrait: named entities, topics, locations and contact handles found in the owner's content, "
        "with sources.", "Very high",
        "A profile of interests, places and correspondents, including sentiment scores."),
    "siri_": Doc(
        "Siri databases not described separately.", "High", "Not reviewed one by one. Assume requests or vocabulary."),
    "siri_sirianalytics": Doc(
        "Siri analytics events waiting for or after delivery.", "High",
        "Request times and assistant identifiers. The event data is binary and not reviewed."),
    "siri_sirireferenceresolution": Doc(
        "Things recently on screen or mentioned, that Siri can refer back to.", "Very high",
        "Can hold on-screen content from any app."),
    "siri_sirivocabulary": Doc(
        "Personal vocabulary Siri uses to recognise speech.", "High", "Names of contacts, apps and other personal terms."),
    "siri_llmcache": Doc(
        "Cache used to route Siri requests, with embeddings.", "High", "Can hold past requests or embeddings of them."),
    "contacts_": Doc(
        "Direct copy of the Contacts databases, one schema per account.", "Very high",
        "Everything in the contact table and more, including notes, change history and deleted-record logs. Removing "
        "rows from contact does not remove them here."),
    "calendar_": Doc(
        "Direct copy of the Calendar database.", "Very high",
        "Everything in calendar_event and more, including attachments' names, alarms, participants and change history. "
        "Removing rows from calendar_event does not remove them here."),
    "kc_": Doc(
        "CoreDuet databases beside knowledgeC.db.", "High", "Not reviewed one by one. Assume device activity."),
    "coreduet_": Doc(
        "System CoreDuet databases beside interactionC.db, readable only by root.", "High",
        "Not reviewed one by one. Assume device activity and contacts."),
    "screentime_": Doc(
        "Screen Time databases.", "High", "App and website use, possibly for family members too."),
    "photos_": Doc(
        "Photos databases beside Photos.sqlite.", "High", "Not reviewed one by one. Assume people, places and image analysis."),
    "fts_main_search_doc": Doc(
        "DuckDB's full-text index over search_doc: words, documents and positions.", "Very high",
        "Every indexed word is stored in readable form, including names and addresses. It changes only when the index "
        "is rebuilt, so words from deleted rows remain until then."),
}

UNKNOWN = Doc("Table with no description in applekg.table_docs.", "High", "Not reviewed. Treat as personal data.")

# ------------------------------------------------ single tables in a mirror --
# (schema prefix, table name pattern) -> Doc, where the table differs from the
# rest of its schema. First match wins.
MIRROR_TABLES: list[tuple[str, str, Doc]] = [
    ("", r"integrityCheck|grdb_migrations|Z_METADATA|Z_MODELCACHE|Z_PRIMARYKEY", Doc(
        "Database housekeeping: versions, migrations or key counters.", "Low", "No personal content expected.")),
    ("contacts_", r"ZABCDNOTE", Doc(
        "Free-text notes on Contacts cards.", "Very high",
        "Whatever the owner wrote about other people. Not present in the contact table.")),
    ("contacts_", r"ZABCDPOSTALADDRESS", Doc(
        "Postal addresses on Contacts cards.", "Very high", "Home and work addresses of other people.")),
    ("calendar_", r"Identity|Participant", Doc(
        "Organisers and attendees of calendar events.", "Very high", "Names, e-mail addresses and phone numbers of other people.")),
    ("calendar_", r"Location", Doc(
        "Places attached to calendar events: title, address, coordinates.", "Very high", "Where the owner has been or will be.")),
    ("biome_databases_intelligenceplatform_entity", r"HolidayEvent|SportsTeams", Doc(
        "Reference list of holidays or sports teams.", "Low", "Mostly Apple's public reference data.")),
    ("biome_sync", r"DevicePeer", Doc(
        "Devices that sync Biome data with this Mac: identifiers, name, model, platform, last sync.", "High",
        "Identifies the owner's devices. Device names often contain a person's name.")),
    ("sugg_entities", r"emailMetadata", Doc(
        "Metadata of e-mails that suggestions were taken from.", "Very high", "Senders, times and tags of received mail.")),
    ("sugg_entities", r"identity\w*", Doc(
        "People as Suggestions has pieced them together from messages: names, phones, e-mails, links.", "Very high",
        "Identity records for other people, many of them not in Contacts.")),
    ("portrait_", r"loc_records\w*", Doc(
        "Places mentioned in the owner's content: coordinates, street, nearby points of interest.", "Very high",
        "Places of interest, possibly including homes and medical or religious sites.")),
    ("portrait_", r"tp_records\w*", Doc(
        "Topics found in the owner's content, with scores and sentiment.", "Very high",
        "Inferred interests and attitudes, which can include sensitive subjects.")),
    ("portrait_", r"cn_\w+|significant_contacts", Doc(
        "Contact handles found in the owner's content.", "Very high", "Phone numbers and e-mail addresses of other people.")),
]


def lookup(schema: str, table: str) -> Doc:
    """The description of one table or view. Always returns something."""
    if schema == "main":
        return TABLES.get(table, UNKNOWN)
    for prefix, pattern, doc in MIRROR_TABLES:
        if schema.startswith(prefix) and re.fullmatch(pattern, table):
            return doc
    best = max((p for p in SCHEMAS if schema.startswith(p)), key=len, default=None)
    return SCHEMAS[best] if best else UNKNOWN


def _qi(name: str) -> str:
    return '"' + name.replace('"', '""') + '"'


def comment_on(con, schema: str, table: str, view: bool = False) -> None:
    """Write one table's or view's description into the store."""
    text = lookup(schema, table).comment()
    if schema != "main":
        text = f"{schema}.{table}: {text}"
    text = text.replace("'", "''")  # COMMENT ON takes a literal, not a parameter
    con.execute(f"COMMENT ON {'VIEW' if view else 'TABLE'} {_qi(schema)}.{_qi(table)} IS '{text}'")


def apply(con, schema: str | None = None) -> int:
    """Comment on every existing table and view, or those of one schema.

    Reads only the catalogue, never rows. Returns how many were commented."""
    rels = con.execute(
        "SELECT table_schema, table_name, table_type FROM information_schema.tables "
        "WHERE table_catalog = current_database() AND table_type IN ('BASE TABLE', 'VIEW')").fetchall()
    rels = [r for r in rels if schema is None or r[0] == schema]
    for s, t, kind in rels:
        comment_on(con, s, t, view=kind == "VIEW")
    return len(rels)
