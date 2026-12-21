-- applekg master schema (DuckDB). Every row carries the snapshot it came from,
-- so several snapshots (user stores, system stores, later re-syncs) live side
-- by side and can be compared. Times are TIMESTAMPTZ in UTC. Decoded protobuf
-- is JSON keyed by field number ({"1": "...", "4": {"2": 7}}); see
-- applekg.protobuf.to_dict. Long-tail SQLite tables are mirrored into one
-- DuckDB schema per source database (see mirror_table and applekg.mirror).

-- ---------------------------------------------------------------- catalog --
CREATE TABLE IF NOT EXISTS snapshot (
    snapshot VARCHAR,          -- e.g. 20261221T020024Z
    created_utc VARCHAR,
    host_os VARCHAR,
    hardware VARCHAR,
    groups VARCHAR,            -- sync groups present
    ingested_at TIMESTAMPTZ
);

CREATE TABLE IF NOT EXISTS source_file (
    snapshot VARCHAR, grp VARCHAR, relpath VARCHAR,
    bytes BIGINT, mtime TIMESTAMPTZ,
    kind VARCHAR               -- sqlite | segb1 | segb2 | plist-binary | ...
);

CREATE TABLE IF NOT EXISTS mirror_table (
    snapshot VARCHAR, grp VARCHAR, relpath VARCHAR,
    schema_name VARCHAR, table_name VARCHAR,
    rows BIGINT, skipped VARCHAR  -- reason when not copied
);

-- ------------------------------------------- knowledge graph (graph.db) --
CREATE TABLE IF NOT EXISTS kg_label (
    snapshot VARCHAR, code VARCHAR, kind VARCHAR,   -- kind: predicate | class
    label VARCHAR
);

CREATE TABLE IF NOT EXISTS kg_fact (
    snapshot VARCHAR,
    source_table VARCHAR,          -- stable_graph | event_graph | expired_*
    subject BIGINT,                -- entity id
    predicate VARCHAR, predicate_label VARCHAR,
    object VARCHAR,                -- literal, class code, or md:<entity id>
    object_entity BIGINT,          -- set when object is md:<id>
    relationship_id BIGINT,        -- 0 = simple fact; else id of a reified edge
    relationship_predicate VARCHAR,-- qualifier of the reified edge (PS1, nm_confidence, ...)
    confidence DOUBLE,
    source_mask BIGINT,            -- `sources` bitmask of contributing pipelines
    source_key VARCHAR,            -- `sourceDuplicates`, e.g. phPerson:<uuid>/L0/070
    ts TIMESTAMPTZ
);

-- ---------------------------------------------------- Biome (SEGB streams) --
CREATE TABLE IF NOT EXISTS biome_record (
    snapshot VARCHAR, grp VARCHAR,
    stream VARCHAR,                -- e.g. App.InFocus
    visibility VARCHAR,            -- restricted | public | ''
    origin VARCHAR,                -- local | remote, + /tombstone for tombstone segments
    device VARCHAR,                -- remote device id
    file VARCHAR, "offset" BIGINT, segb_version BIGINT,
    state VARCHAR,                 -- Written | Deleted | Unknown
    ts TIMESTAMPTZ, ts2 TIMESTAMPTZ, crc_ok BOOLEAN,
    payload BLOB,                  -- raw record (NULL when ingested without payloads)
    decoded JSON                   -- protobuf, field-number keyed
);

-- ------------------------------------------------------ Biome (Set.db) --
CREATE TABLE IF NOT EXISTS biome_set_item (
    snapshot VARCHAR, grp VARCHAR,
    set_key VARCHAR,               -- Set[assoc]@source, e.g. App.Intents.IndexedEntity@com.apple.mail
    set_name VARCHAR, associated_set VARCHAR, source_identifier VARCHAR,
    file VARCHAR,
    instance_hash BIGINT, source_item_id_hash BIGINT, content_hash BIGINT,
    device_row_id BIGINT, sequence_number BIGINT,
    written_at TIMESTAMPTZ, deleted_at TIMESTAMPTZ,
    container VARCHAR,             -- e.g. v1+lzfse
    content BLOB,                  -- raw (only with keep_payload)
    content_decoded JSON,          -- see applekg.codec.decode_blob
    metacontent_decoded JSON,
    fields JSON                    -- indexed metacontent_field columns
);

CREATE TABLE IF NOT EXISTS biome_set_state (
    snapshot VARCHAR, grp VARCHAR, set_key VARCHAR, file VARCHAR,
    key VARCHAR, value VARCHAR
);

-- ----------------------------------------------- interactionC (CoreDuet) --
CREATE TABLE IF NOT EXISTS interaction (
    snapshot VARCHAR, grp VARCHAR, file VARCHAR,
    pk BIGINT, uuid VARCHAR,
    bundle_id VARCHAR, target_bundle_id VARCHAR,
    direction BIGINT, direction_label VARCHAR,   -- 0 incoming, 1 outgoing
    mechanism BIGINT, is_response BOOLEAN,
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
    account VARCHAR, domain_identifier VARCHAR, derived_intent_identifier VARCHAR,
    group_name VARCHAR, content_url VARCHAR, location_uuid VARCHAR,
    sender_pk BIGINT,              -- -> interaction_contact.pk
    recipient_count BIGINT,
    recipient_pks BIGINT[],        -- -> interaction_contact.pk
    keywords VARCHAR[]
);

CREATE TABLE IF NOT EXISTS interaction_contact (
    snapshot VARCHAR, grp VARCHAR, file VARCHAR,
    pk BIGINT, identifier VARCHAR, custom_identifier VARCHAR,
    display_name VARCHAR,
    person_id VARCHAR,             -- Contacts identifier when known
    person_id_type BIGINT, type BIGINT, display_type BIGINT,
    incoming_sender_count BIGINT, incoming_recipient_count BIGINT, outgoing_recipient_count BIGINT,
    created_at TIMESTAMPTZ,
    first_incoming_sender_at TIMESTAMPTZ, first_incoming_recipient_at TIMESTAMPTZ, first_outgoing_recipient_at TIMESTAMPTZ,
    last_incoming_sender_at TIMESTAMPTZ, last_incoming_recipient_at TIMESTAMPTZ, last_outgoing_recipient_at TIMESTAMPTZ
);

-- ------------------------------------------------- knowledgeC (CoreDuet) --
CREATE TABLE IF NOT EXISTS kc_event (
    snapshot VARCHAR, grp VARCHAR, file VARCHAR,
    pk BIGINT, stream VARCHAR,     -- e.g. /app/usage, /display/isBacklit
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, created_at TIMESTAMPTZ,
    seconds_from_gmt BIGINT,
    value_string VARCHAR, value_integer BIGINT, value_double DOUBLE, value_type BIGINT,
    confidence DOUBLE, uuid VARCHAR,
    bundle_id VARCHAR,
    source JSON,                   -- ZSOURCE row (bundleid, itemid, groupid, deviceid, ...)
    metadata JSON                  -- structured + custom metadata, keyed by metadata key
);

-- ---------------------------------------------------------------- Photos --
CREATE TABLE IF NOT EXISTS photo_person (
    snapshot VARCHAR, pk BIGINT, uuid VARCHAR,
    display_name VARCHAR, full_name VARCHAR, face_count BIGINT,
    type BIGINT, verified_type BIGINT, detection_type BIGINT,
    age_type BIGINT, gender_type BIGINT,
    merge_target_pk BIGINT,
    md_id VARCHAR,                 -- IntelligencePlatform id (links to graph)
    person_uri VARCHAR, is_me_confidence DOUBLE,
    contact_matching JSON
);

CREATE TABLE IF NOT EXISTS photo_face (
    snapshot VARCHAR, pk BIGINT, uuid VARCHAR,
    person_pk BIGINT, asset_pk BIGINT,
    age_type BIGINT, gender_type BIGINT, quality DOUBLE,
    manual BOOLEAN, hidden BOOLEAN
);

CREATE TABLE IF NOT EXISTS photo_asset (
    snapshot VARCHAR, pk BIGINT, uuid VARCHAR,
    created_at TIMESTAMPTZ, added_at TIMESTAMPTZ,
    latitude DOUBLE, longitude DOUBLE,
    kind BIGINT,                  -- 0 photo, 1 video
    favorite BOOLEAN, hidden BOOLEAN, trashed BOOLEAN,
    moment_pk BIGINT, filename VARCHAR
);

CREATE TABLE IF NOT EXISTS photo_moment (
    snapshot VARCHAR, pk BIGINT, uuid VARCHAR,
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ,
    title VARCHAR, subtitle VARCHAR,
    latitude DOUBLE, longitude DOUBLE, asset_count BIGINT
);

-- --------------------------------------------------------------- Contacts --
CREATE TABLE IF NOT EXISTS contact (
    snapshot VARCHAR, grp VARCHAR,
    source VARCHAR,                -- the .abcddb it came from (one per account under Sources/)
    pk BIGINT, uid VARCHAR,        -- ZUNIQUEID, e.g. <uuid>:ABPerson
    kind VARCHAR,                  -- person | organization
    display_name VARCHAR, first_name VARCHAR, middle_name VARCHAR, last_name VARCHAR,
    nickname VARCHAR, organization VARCHAR, department VARCHAR, job_title VARCHAR,
    birthday TIMESTAMPTZ, created_at TIMESTAMPTZ, modified_at TIMESTAMPTZ,
    is_me BOOLEAN,
    emails VARCHAR[], phones VARCHAR[],
    groups VARCHAR[],
    details JSON                   -- labelled emails, phones, addresses, urls, related names, social profiles
);

-- --------------------------------------------------------------- Calendar --
CREATE TABLE IF NOT EXISTS calendar_event (
    snapshot VARCHAR, grp VARCHAR,
    pk BIGINT, uuid VARCHAR,
    kind VARCHAR,                  -- event | reminder (entity_type 2 | 3)
    entity_type BIGINT,
    summary VARCHAR, description VARCHAR,
    start_at TIMESTAMPTZ, end_at TIMESTAMPTZ, start_tz VARCHAR, all_day BOOLEAN,
    calendar VARCHAR, store VARCHAR,
    location VARCHAR, location_address VARCHAR, latitude DOUBLE, longitude DOUBLE,
    status BIGINT, availability BIGINT, has_recurrences BOOLEAN,
    url VARCHAR, conference_url VARCHAR, organizer VARCHAR,
    created_at TIMESTAMPTZ, modified_at TIMESTAMPTZ, due_at TIMESTAMPTZ, completed_at TIMESTAMPTZ,
    attendee_count BIGINT,
    attendees JSON                 -- [{name, email, phone, status, role, is_self}]
);

-- Expanded occurrences of repeating events (Calendar's own cache, a window around the sync date).
CREATE TABLE IF NOT EXISTS calendar_occurrence (
    snapshot VARCHAR, event_pk BIGINT, start_at TIMESTAMPTZ, end_at TIMESTAMPTZ
);

-- ----------------------------------------------------------------- search --
-- One searchable document per item across every source, built by the
-- `search` ingest step (store.ingest_search) and indexed with DuckDB's
-- full-text extension (schema fts_main_search_doc; see api.AppleData.search).
CREATE TABLE IF NOT EXISTS search_doc (
    snapshot VARCHAR,
    doc_id VARCHAR,                -- source:ref@snapshot (unique)
    source VARCHAR,                -- biome | biome_set | graph | contact | calendar | message_contact
                                   -- | interaction | knowledgeC | photo_moment | photo_person
    ref VARCHAR,                   -- key of the item in its own table (see AppleData.search_item)
    title VARCHAR,                 -- stream, set, name, summary ...
    ts TIMESTAMPTZ,
    body VARCHAR,                  -- every string in the item, decoded JSON included
    fields JSON                    -- structured values, named protobuf fields included (search filters)
);

-- ------------------------------------------------------------------ views --
-- Every dated appearance of a calendar event: one-off events at their own time,
-- repeating ones at each cached occurrence.
CREATE OR REPLACE VIEW calendar_entry AS
SELECT e.snapshot, e.pk AS event_pk, e.start_at, e.end_at, e.all_day, e.summary, e.calendar, e.location,
       e.attendee_count, false AS repeats
FROM calendar_event e WHERE e.kind = 'event' AND NOT e.has_recurrences
UNION ALL
SELECT e.snapshot, e.pk, o.start_at, o.end_at, e.all_day, e.summary, e.calendar, e.location,
       e.attendee_count, true
FROM calendar_event e JOIN calendar_occurrence o ON o.snapshot = e.snapshot AND o.event_pk = e.pk
WHERE e.kind = 'event' AND e.has_recurrences;

-- One row per graph entity: its class and name (simple facts only).
CREATE OR REPLACE VIEW kg_entity AS
SELECT f.snapshot, f.subject AS entity,
       max(CASE WHEN f.predicate = 'PS1' THEN f.object END) AS class_code,
       max(CASE WHEN f.predicate = 'PS1' THEN l.label END) AS class_label,
       max(CASE WHEN f.predicate = 'PS33' THEN f.object END) AS name,
       bool_or(f.predicate = 'nm_isCurrentUser' AND f.object IN ('1', 'true')) AS is_current_user,
       count(*) AS simple_facts
FROM kg_fact f
LEFT JOIN kg_label l ON l.snapshot = f.snapshot AND l.code = f.object AND l.kind = 'class'
WHERE f.source_table = 'stable_graph' AND f.relationship_id = 0
GROUP BY 1, 2;

-- One row per reified edge, qualifiers folded into a JSON object.
CREATE OR REPLACE VIEW kg_edge AS
SELECT snapshot, source_table, subject, predicate,
       any_value(predicate_label) AS predicate_label,
       relationship_id,
       max(confidence) AS confidence,
       json_group_object(relationship_predicate, object) AS qualifiers,
       max(object_entity) AS target_entity,
       min(ts) AS ts
FROM kg_fact
WHERE relationship_id <> 0
GROUP BY snapshot, source_table, subject, predicate, relationship_id;

-- Every place a person shows up, across sources, with a display name when known.
CREATE OR REPLACE VIEW person_mention AS
SELECT snapshot, 'graph' AS source, CAST(entity AS VARCHAR) AS key, name AS display_name,
       NULL::VARCHAR AS contact_id, NULL::BIGINT AS weight
FROM kg_entity WHERE class_code = 'SB104'
UNION ALL
SELECT snapshot, 'photos', uuid, coalesce(nullif(full_name, ''), nullif(display_name, '')), NULL, face_count
FROM photo_person WHERE merge_target_pk IS NULL
UNION ALL
SELECT snapshot, 'interactionC', identifier, display_name, person_id,
       coalesce(incoming_sender_count, 0) + coalesce(incoming_recipient_count, 0) + coalesce(outgoing_recipient_count, 0)
FROM interaction_contact
UNION ALL
SELECT snapshot, 'contacts', uid, display_name, split_part(uid, ':', 1), NULL
FROM contact WHERE kind = 'person';

-- App foreground switches from the Biome App.InFocus stream (fields: known_fields.py).
CREATE OR REPLACE VIEW app_focus AS
SELECT snapshot, ts,
       decoded->>'$."6"' AS bundle_id,
       TRY_CAST(decoded->>'$."3"' AS BIGINT) = 1 AS starting,
       decoded->>'$."9"' AS short_version,
       origin, device
FROM biome_record
WHERE stream = 'App.InFocus' AND state = 'Written' AND decoded IS NOT NULL;

-- Installed apps as Biome's App.InstalledApp set records them.
CREATE OR REPLACE VIEW installed_app AS
SELECT snapshot, written_at, deleted_at,
       content_decoded->'value'->>'$."1"' AS bundle_id,
       content_decoded->'value'->>'$."3"' AS name,
       metacontent_decoded->'value'->>'$."2"' AS version
FROM biome_set_item WHERE set_name = 'App.InstalledApp';

-- Apple Intelligence's index of app entities (Mail, Safari, Photos, Messages, ...).
CREATE OR REPLACE VIEW indexed_entity AS
SELECT snapshot, source_identifier AS app, written_at, deleted_at,
       fields->>'FB9FC' AS type_identifier,
       fields->>'FB9FE' AS entity_id,
       content_decoded, metacontent_decoded
FROM biome_set_item WHERE set_name = 'App.Intents.IndexedEntity';
