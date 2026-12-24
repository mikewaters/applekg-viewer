"""Cross-source full-text search over the master store.

``build_docs`` fills ``search_doc`` with one document per item (Biome records
and Set items, graph entities, Contacts, Calendar, interactionC, knowledgeC,
Photos), taking every string out of decoded JSON. ``build_index`` indexes it
with DuckDB's ``fts`` extension (BM25 ranking, English stemming). The index
does not follow later changes to the table, so ingest rebuilds it.
"""

from __future__ import annotations

import re
from datetime import date, datetime

from . import known_fields, table_docs

# A JSON string *value* (a string followed by , } or ], not a key followed by :)
_STRINGS = r'"((?:[^"\\]|\\.)*)"\s*[,}\]]'


def _s(expr: str) -> str:
    """SQL: every string value inside a JSON expression, space-separated."""
    return f"coalesce(array_to_string(regexp_extract_all(CAST({expr} AS VARCHAR), '{_STRINGS}', 1), ' '), '')"


def _txt(*exprs: str) -> str:
    return "concat_ws(' ', " + ", ".join(exprs) + ")"


def _obj(*cols: str) -> str:
    """SQL: a JSON object of columns, keyed by column name (NULLs dropped later)."""
    return "json_object(" + ", ".join(f"'{c}', {c}" for c in cols) + ")"


def _named(json_expr: str, names: dict[str, str], prefix: str = "") -> str:
    """SQL: json_object(name, <json_expr at field path>, ...) for a known_fields map."""
    if not names:
        return "'{}'::JSON"
    parts = []
    for path, name in names.items():
        jp = "$" + prefix + "".join(f'."{k}"' for k in path.split("."))
        parts.append(f"'{name}', json_extract({json_expr}, '{jp}')")
    return "json_object(" + ", ".join(parts) + ")"


def _merge(*exprs: str) -> str:
    """SQL: shallow-merge JSON objects left to right, dropping null values."""
    out = exprs[0]
    for e in exprs[1:]:
        out = f"json_merge_patch({out}, coalesce({e}, '{{}}'::JSON))"
    return out


def _biome_fields() -> str:
    named = " ".join(f"WHEN '{st}' THEN {_named('decoded', names)}" for st, names in known_fields.STREAMS.items())
    named_case = f"CASE stream {named} ELSE '{{}}'::JSON END" if named else "'{}'::JSON"
    return _merge(_obj("stream", "state", "origin", "device"),
                  "CASE WHEN json_type(decoded) = 'OBJECT' THEN decoded END", named_case)


def _set_fields() -> str:
    cases = []
    for set_name, parts in known_fields.SETS.items():
        objs = [_named("content_decoded", parts.get("content", {}), ".value"),
                _named("metacontent_decoded", parts.get("meta", {}), ".value"),
                _named("fields", {k: v for k, v in parts.get("fields", {}).items()})]
        cases.append(f"WHEN '{set_name}' THEN {_merge(*objs)}")
    named_case = f"CASE set_name {' '.join(cases)} ELSE '{{}}'::JSON END" if cases else "'{}'::JSON"
    return _merge("json_object('set_name', set_name, 'source', source_identifier, 'deleted', deleted_at IS NOT NULL)",
                  "CASE WHEN json_type(fields) = 'OBJECT' THEN fields END", named_case)


# source -> SELECT ref, title, ts, body, fields FROM ... (filtered on snapshot = $snap).
# body is free text for the full-text index; fields is a JSON object of the
# item's structured values (named protobuf fields included) for field filters.
SOURCES: dict[str, str] = {
    "biome": f"""SELECT file || '#' || "offset", stream, ts, {_s('decoded')}, {_biome_fields()}
                 FROM biome_record WHERE snapshot = $snap AND decoded IS NOT NULL""",
    "biome_set": f"""SELECT set_key || '#' || file || '#' || sequence_number, set_key, written_at,
                            {_txt(_s('content_decoded'), _s('metacontent_decoded'), _s('fields'))}, {_set_fields()}
                     FROM biome_set_item WHERE snapshot = $snap""",
    "graph": """SELECT CAST(f.subject AS VARCHAR), any_value(e.name), max(f.ts),
                       string_agg(DISTINCT f.object, ' '),
                       json_object('class', any_value(e.class_label), 'name', any_value(e.name),
                                   'is_current_user', any_value(e.is_current_user))
                FROM kg_fact f LEFT JOIN kg_entity e ON e.snapshot = f.snapshot AND e.entity = f.subject
                WHERE f.snapshot = $snap AND f.relationship_id = 0 AND f.object_entity IS NULL
                      AND f.predicate <> 'PS1'
                GROUP BY f.subject""",
    "contact": f"""SELECT uid, display_name, modified_at,
                          {_txt('display_name', 'organization', 'department', 'job_title', 'nickname',
                                "array_to_string(emails, ' ')", "array_to_string(phones, ' ')",
                                "array_to_string(groups, ' ')", _s('details'))},
                          {_obj('kind', 'display_name', 'first_name', 'last_name', 'organization', 'department',
                                'job_title', 'nickname', 'birthday', 'is_me', 'emails', 'phones', 'groups')}
                   FROM contact WHERE snapshot = $snap""",
    "calendar": f"""SELECT CAST(pk AS VARCHAR), summary, coalesce(start_at, due_at),
                           {_txt('summary', 'description', 'calendar', 'location', 'location_address',
                                 'organizer', 'conference_url', 'url', _s('attendees'))},
                           {_obj('kind', 'summary', 'calendar', 'store', 'location', 'organizer', 'all_day',
                                 'has_recurrences', 'attendee_count', 'start_at', 'end_at', 'due_at',
                                 'completed_at', 'status')}
                    FROM calendar_event WHERE snapshot = $snap""",
    "message_contact": f"""SELECT CAST(pk AS VARCHAR), display_name,
                                  greatest(last_incoming_sender_at, last_outgoing_recipient_at),
                                  {_txt('display_name', 'identifier', 'custom_identifier')},
                                  {_obj('display_name', 'identifier', 'person_id', 'incoming_sender_count',
                                        'outgoing_recipient_count')}
                           FROM interaction_contact WHERE snapshot = $snap""",
    "interaction": f"""SELECT CAST(pk AS VARCHAR), bundle_id, start_at,
                              {_txt('bundle_id', 'target_bundle_id', 'group_name', 'account',
                                    'domain_identifier', "array_to_string(keywords, ' ')")},
                              {_obj('bundle_id', 'target_bundle_id', 'direction_label', 'mechanism', 'is_response',
                                    'account', 'group_name', 'recipient_count', 'sender_pk')}
                       FROM interaction WHERE snapshot = $snap""",
    "knowledgeC": f"""SELECT CAST(pk AS VARCHAR), stream, start_at,
                             {_txt('value_string', 'bundle_id', _s('metadata'), _s('source'))},
                             {_merge(_obj('stream', 'bundle_id', 'value_string', 'value_integer', 'value_double',
                                          'end_at'),
                                     "CASE WHEN json_type(metadata) = 'OBJECT' THEN metadata END",
                                     "CASE WHEN json_type(source) = 'OBJECT' THEN source END")}
                      FROM kc_event WHERE snapshot = $snap""",
    "photo_moment": f"""SELECT CAST(pk AS VARCHAR), title, start_at, concat_ws(' ', title, subtitle),
                               {_obj('title', 'subtitle', 'asset_count', 'latitude', 'longitude', 'end_at')}
                        FROM photo_moment WHERE snapshot = $snap""",
    "photo_person": f"""SELECT CAST(pk AS VARCHAR), coalesce(nullif(full_name, ''), display_name), NULL,
                               concat_ws(' ', full_name, display_name),
                               {_obj('full_name', 'display_name', 'face_count', 'verified_type', 'md_id')}
                        FROM photo_person WHERE snapshot = $snap AND merge_target_pk IS NULL""",
}

# source -> (table, SQL expression equal to ref) to fetch the item behind a hit
TARGETS: dict[str, tuple[str, str]] = {
    "biome": ("biome_record", "file || '#' || \"offset\""),
    "biome_set": ("biome_set_item", "set_key || '#' || file || '#' || sequence_number"),
    "graph": ("kg_entity", "CAST(entity AS VARCHAR)"),
    "contact": ("contact", "uid"),
    "calendar": ("calendar_event", "CAST(pk AS VARCHAR)"),
    "message_contact": ("interaction_contact", "CAST(pk AS VARCHAR)"),
    "interaction": ("interaction", "CAST(pk AS VARCHAR)"),
    "knowledgeC": ("kc_event", "CAST(pk AS VARCHAR)"),
    "photo_moment": ("photo_moment", "CAST(pk AS VARCHAR)"),
    "photo_person": ("photo_person", "CAST(pk AS VARCHAR)"),
}

INDEX_SCHEMA = "fts_main_search_doc"


def build_docs(con, snapshot: str) -> int:
    """Replace one snapshot's search documents. Returns how many were written."""
    con.execute("DELETE FROM search_doc WHERE snapshot = ?", [snapshot])
    total = 0
    for source, select in SOURCES.items():
        sql = select.replace("$snap", "?")
        con.execute(f"""
            INSERT INTO search_doc
            SELECT ?, ? || ':' || ref || '@' || ?, ?, ref, title, ts, body, fields
            FROM ({sql}) AS s(ref, title, ts, body, fields)
            WHERE ref IS NOT NULL""", [snapshot, source, snapshot, source, snapshot])
        total += con.execute("SELECT count(*) FROM search_doc WHERE snapshot = ? AND source = ?",
                             [snapshot, source]).fetchone()[0]
    return total


def build_index(con) -> bool:
    """(Re)build the full-text index over search_doc. False if fts is unavailable
    (no network for the first INSTALL); search then falls back to substring matching."""
    try:
        con.execute("INSTALL fts")
        con.execute("LOAD fts")
    except Exception:  # noqa: BLE001 - offline and not installed yet
        return False
    con.execute("PRAGMA create_fts_index('search_doc', 'doc_id', 'title', 'body', "
                "stemmer = 'english', stopwords = 'english', overwrite = 1)")
    table_docs.apply(con, INDEX_SCHEMA)
    return True


# ------------------------------------------------------------ query syntax --
# Free words are ranked by the full-text index. Terms with an operator filter
# on structured values:
#   bundle_id:ghostty        field contains (case-insensitive); * is a wildcard
#   bundle_id=com.apple.mail field equals exactly
#   short_version>1.4  face_count>=10  ts>2026-12-01  ts<2026-12-21
#   source:biome  title:App.InFocus  stream:App.InFocus
# Field names are those shown in a result's fields (named protobuf fields such
# as bundle_id, or raw field numbers: 6:ghostty). Quote values with spaces:
# summary:"birthday party".
_TERM = re.compile(r'(?P<key>[\w.]+)(?P<op>>=|<=|=|:|>|<)(?P<val>"[^"]*"|\S+)|(?P<word>"[^"]*"|\S+)')
_COLUMNS = {"source", "title", "ts", "snapshot"}


def parse(text: str) -> tuple[str, list[tuple[str, str, str]]]:
    """Split a query into free text and (key, op, value) filters."""
    words, filters = [], []
    for m in _TERM.finditer(text or ""):
        if m.group("word"):
            words.append(m.group("word").strip('"'))
        else:
            filters.append((m.group("key"), m.group("op"), m.group("val").strip('"')))
    return " ".join(w for w in words if w), filters


def _key_expr(key: str, alias: str) -> str:
    if key in _COLUMNS:
        return f"CAST({alias}.{key} AS VARCHAR)" if key != "ts" else f"{alias}.ts"
    path = "$" + "".join(f'."{k}"' for k in key.split("."))
    return f"json_extract_string({alias}.fields, '{path}')"


def _time(v: str) -> datetime | None:
    try:
        return datetime.fromisoformat(v)
    except ValueError:
        try:
            d = date.fromisoformat(v)
            return datetime(d.year, d.month, d.day)
        except ValueError:
            return None


def filter_sql(filters: list[tuple[str, str, str]], alias: str = "d") -> tuple[str, list]:
    """SQL conditions (each starting with AND) and their parameters."""
    sql, params = "", []
    for key, op, val in filters:
        expr = _key_expr(key, alias)
        if op == ":":
            sql += f" AND {expr} ILIKE ?"
            params.append(val.replace("*", "%") if "*" in val else f"%{val}%")
        elif op == "=":
            sql += f" AND lower({expr}) = lower(?)"
            params.append(val)
        elif key == "ts":
            t = _time(val)
            if t is None:
                raise ValueError(f"not a date or time: {val!r}")
            sql += f" AND {alias}.ts {op} ?"
            params.append(t)
        else:  # numeric comparison when both sides are numbers, else text
            sql += (f" AND (CASE WHEN TRY_CAST(? AS DOUBLE) IS NOT NULL THEN TRY_CAST({expr} AS DOUBLE) {op} "
                    f"TRY_CAST(? AS DOUBLE) ELSE {expr} {op} ? END)")
            params += [val, val, val]
    return sql, params


def field_names(con, source: str | None = None, sample: int = 20000) -> list[str]:
    """Field names seen in (a sample of) the documents, for help text."""
    cond = "WHERE source = ?" if source else ""
    rows = con.execute(f"""SELECT DISTINCT unnest(json_keys(fields)) AS k
                           FROM (SELECT fields FROM search_doc {cond} USING SAMPLE {int(sample)} ROWS)
                           ORDER BY k""", [source] if source else []).fetchall()
    return [r[0] for r in rows]
