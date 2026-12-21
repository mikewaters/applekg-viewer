"""A small query facade over the master store, for higher-level tools.

    from applekg import AppleData
    with AppleData() as d:                      # data/applekg.duckdb, read-only
        d.tables()                              # master tables and views
        d.sql("SELECT * FROM kg_entity LIMIT 5")   # list of dicts
        d.df("SELECT ...")                      # a DuckDB relation (.fetchall(), .pl(), .df())
        d.people(min_weight=5)
        d.timeline("2026-12-01", "2026-12-02")
        d.set_items("App.Intents.IndexedEntity", source="com.apple.reminders", limit=20)

Readers that work straight on a snapshot (no DuckDB) live in their modules:
graph.KnowledgeGraph, segb.read_file, biome_sets.read_set,
interactions.InteractionStore, knowledge.KnowledgeStore, photos.PhotosLibrary.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from pathlib import Path
from typing import Any

import duckdb

from . import search, store



@dataclass
class Query:
    """A SELECT without ORDER BY / LIMIT, so it can be counted and paged.
    ``order`` is its default ORDER BY, in terms of its output columns."""
    sql: str
    params: list = field(default_factory=list)
    order: str | None = None


class AppleData:
    def __init__(self, db: Path = store.DEFAULT_DB, snapshot: str | None = None):
        self.con = store.connect(db, read_only=True)
        self.snapshot = snapshot  # None = all snapshots

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> AppleData:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- raw access ---------------------------------------------------------
    def df(self, sql: str, params: list | None = None) -> duckdb.DuckDBPyRelation:
        return self.con.sql(sql, params=params)

    def sql(self, sql: str, params: list | None = None, limit: int | None = None) -> list[dict[str, Any]]:
        """Rows as dicts. Safe to call from several threads (one cursor per call)."""
        cur = self.con.cursor()
        try:
            cur.execute(sql, params or [])
            cols = [d[0] for d in cur.description]
            rows = cur.fetchmany(limit) if limit else cur.fetchall()
            return [dict(zip(cols, r)) for r in rows]
        finally:
            cur.close()

    # -- paging -------------------------------------------------------------
    def rows(self, q: Query, limit: int | None = None) -> list[dict[str, Any]]:
        """All rows of a query in its default order (the first ``limit``)."""
        return self.page(q, 0, limit) if limit else self.page(q, 0, None)

    def page(self, q: Query, offset: int = 0, limit: int | None = 100, sort: str | None = None,
             descending: bool = False) -> list[dict[str, Any]]:
        """One page of a query. ``sort`` is an output column name; without it
        the query's own order is used."""
        if sort:
            if not re.fullmatch(r"\w+", sort):
                raise ValueError(f"bad sort column: {sort!r}")
            order = f' ORDER BY "{sort}" {"DESC" if descending else "ASC"} NULLS LAST'
        else:
            order = f" ORDER BY {q.order}" if q.order else ""
        lim = " LIMIT ? OFFSET ?" if limit else (" OFFSET ?" if offset else "")
        extra = [limit, offset] if limit else ([offset] if offset else [])
        return self.sql(f"SELECT * FROM ({q.sql}) _q{order}{lim}", q.params + extra)

    def count(self, q: Query) -> int:
        return self.sql(f"SELECT count(*) AS n FROM ({q.sql}) _q", q.params)[0]["n"]

    @property
    def is_mock(self) -> bool:
        return any("(mock)" in (s.get("host_os") or "") for s in self.snapshots())

    # -- summaries (cheap aggregate queries for dashboards) -----------------
    def overview(self) -> dict[str, int]:
        w, p = self._snap()
        out = {}
        for t in ("kg_entity", "kg_edge", "biome_record", "biome_set_item", "interaction", "interaction_contact",
                  "kc_event", "photo_person", "photo_asset", "photo_moment", "contact", "calendar_event"):
            out[t] = self.sql(f"SELECT count(*) n FROM {t} WHERE true{w}", p)[0]["n"]
        out["mirrored_tables"] = self.sql("SELECT count(*) n FROM mirror_table WHERE skipped IS NULL")[0]["n"]
        return out

    def streams(self) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"""SELECT stream, count(*) AS records, count(*) FILTER (state = 'Written') AS written,
                                   count(decoded) AS decoded, min(ts) AS first, max(ts) AS last,
                                   string_agg(DISTINCT origin, ', ') AS origins
                            FROM biome_record WHERE true{w} GROUP BY stream ORDER BY records DESC""", p)

    def stream_records_query(self, stream: str, state: str | None = "Written") -> Query:
        w, p = self._snap()
        st = " AND state = ?" if state else ""
        return Query(f"""SELECT ts, origin, device, state, crc_ok, decoded FROM biome_record
                         WHERE stream = ?{st}{w}""", [stream] + ([state] if state else []) + p, "ts DESC")

    def stream_records(self, stream: str, state: str | None = "Written", limit: int = 200) -> list[dict[str, Any]]:
        return self.rows(self.stream_records_query(stream, state), limit)

    def sets(self) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"""SELECT set_name, source_identifier AS source, count(*) AS items,
                                   count(*) FILTER (deleted_at IS NULL) AS live, max(written_at) AS last_written
                            FROM biome_set_item WHERE true{w} GROUP BY 1, 2 ORDER BY items DESC""", p)

    def classes(self) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"""SELECT class_code, class_label, count(*) AS entities, count(name) AS named
                            FROM kg_entity WHERE true{w} GROUP BY 1, 2 ORDER BY entities DESC""", p)

    def entities(self, class_code: str | None = None, search: str | None = None,
                 limit: int = 500) -> list[dict[str, Any]]:
        return self.rows(self.entities_query(class_code, search), limit)

    def entities_query(self, class_code: str | None = None, search: str | None = None) -> Query:
        w, p = self._snap()
        cond, params = "", []
        if class_code:
            cond += " AND class_code = ?"
            params.append(class_code)
        if search:
            cond += " AND (name ILIKE ? OR CAST(entity AS VARCHAR) LIKE ?)"
            params += [f"%{search}%", f"%{search}%"]
        return Query(f"""SELECT entity, class_label, name, is_current_user, simple_facts FROM kg_entity
                         WHERE true{cond}{w}""", params + p, "name NULLS LAST, entity")

    def top_apps(self, start: str, end: str, limit: int = 15) -> list[dict[str, Any]]:
        """Apps by number of times brought to the front (Biome App.InFocus)."""
        w, p = self._snap()
        return self.sql(f"""SELECT bundle_id, count(*) AS switches FROM app_focus
                            WHERE starting AND ts BETWEEN ? AND ?{w}
                            GROUP BY 1 ORDER BY 2 DESC LIMIT ?""", [start, end, *p, limit])

    def activity_by_day(self, start: str, end: str) -> list[dict[str, Any]]:
        """Per day: app switches, messages, photos and calendar events."""
        w, p = self._snap()
        return self.sql(f"""
            SELECT day, sum(apps) AS app_switches, sum(msgs) AS interactions, sum(photos) AS photos,
                   sum(events) AS events FROM (
                SELECT date_trunc('day', ts) AS day, 1 AS apps, 0 AS msgs, 0 AS photos, 0 AS events
                FROM app_focus WHERE starting AND ts BETWEEN ? AND ?{w}
                UNION ALL SELECT date_trunc('day', start_at), 0, 1, 0, 0 FROM interaction WHERE start_at BETWEEN ? AND ?{w}
                UNION ALL SELECT date_trunc('day', created_at), 0, 0, 1, 0 FROM photo_asset WHERE created_at BETWEEN ? AND ?{w}
                UNION ALL SELECT date_trunc('day', start_at), 0, 0, 0, 1 FROM calendar_entry WHERE start_at BETWEEN ? AND ?{w}
            ) GROUP BY day ORDER BY day""", [start, end, *p] * 4)

    def time_range(self) -> tuple[Any, Any]:
        """First and last timestamp of activity (app focus, interactions, knowledgeC)."""
        w, p = self._snap()
        r = self.sql(f"""SELECT min(t) AS a, max(t) AS b FROM (
                            SELECT ts AS t FROM app_focus WHERE true{w}
                            UNION ALL SELECT start_at FROM interaction WHERE true{w}
                            UNION ALL SELECT start_at FROM kc_event WHERE true{w})""", p * 3)[0]
        return r["a"], r["b"]

    def contacts(self, limit: int = 500) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"""SELECT display_name, identifier,
                                   coalesce(incoming_sender_count, 0) AS received,
                                   coalesce(outgoing_recipient_count, 0) AS sent,
                                   greatest(last_incoming_sender_at, last_outgoing_recipient_at) AS last_contact
                            FROM interaction_contact WHERE true{w}
                            ORDER BY received + sent DESC LIMIT ?""", p + [limit])

    def moments(self, limit: int = 500) -> list[dict[str, Any]]:
        return self.rows(self.moments_query(), limit)

    def moments_query(self) -> Query:
        w, p = self._snap()
        return Query(f"""SELECT start_at, end_at, title, asset_count, latitude, longitude FROM photo_moment
                         WHERE true{w}""", p, "start_at DESC")

    def photo_people_query(self) -> Query:
        w, p = self._snap()
        return Query(f"""SELECT coalesce(nullif(full_name, ''), '(unnamed)') AS name, face_count, verified_type, md_id
                         FROM photo_person WHERE merge_target_pk IS NULL{w}""", p, "face_count DESC")

    def tables(self) -> list[dict[str, Any]]:
        return self.sql("""SELECT table_schema AS schema, table_name AS name, table_type AS type
                           FROM information_schema.tables ORDER BY 1, 2""")

    def snapshots(self) -> list[dict[str, Any]]:
        return self.sql("SELECT * FROM snapshot ORDER BY snapshot")

    def _snap(self, alias: str = "") -> tuple[str, list]:
        if not self.snapshot:
            return "", []
        col = f"{alias}.snapshot" if alias else "snapshot"
        return f" AND {col} = ?", [self.snapshot]

    # -- people -------------------------------------------------------------
    def people(self, min_weight: int = 0) -> list[dict[str, Any]]:
        """Person mentions across graph, Photos and interactionC, heaviest first."""
        w, p = self._snap()
        return self.sql(f"""SELECT * FROM person_mention WHERE coalesce(weight, 0) >= ?{w}
                            ORDER BY weight DESC NULLS LAST, display_name""", [min_weight, *p])

    def entity(self, entity_id: int) -> dict[str, Any]:
        """A graph entity with its simple facts and reified edges."""
        w, p = self._snap()
        facts = self.sql(f"""SELECT predicate, predicate_label, object, object_entity, confidence, ts
                             FROM kg_fact WHERE subject = ? AND relationship_id = 0{w}""", [entity_id, *p])
        edges = self.sql(f"SELECT * FROM kg_edge WHERE subject = ?{w}", [entity_id, *p])
        return {"entity": entity_id, "facts": facts, "edges": edges}

    # -- time ---------------------------------------------------------------
    def timeline(self, start: str, end: str, limit: int = 1000) -> list[dict[str, Any]]:
        """Interactions, knowledgeC events, Biome app focus, photos and calendar events between two times."""
        return self.rows(self.timeline_query(start, end), limit)

    def timeline_query(self, start: str, end: str) -> Query:
        w, p = self._snap()
        return Query(f"""
            SELECT * FROM (
                SELECT start_at AS ts, 'interaction' AS kind, bundle_id AS what, direction_label AS detail, snapshot
                FROM interaction WHERE start_at BETWEEN ? AND ?{w}
                UNION ALL
                SELECT start_at, 'knowledgeC', stream, coalesce(value_string, CAST(value_integer AS VARCHAR)), snapshot
                FROM kc_event WHERE start_at BETWEEN ? AND ?{w}
                UNION ALL
                SELECT ts, 'biome:' || stream, decoded->>'$."6"', state, snapshot
                FROM biome_record WHERE stream = 'App.InFocus' AND ts BETWEEN ? AND ?{w}
                UNION ALL
                SELECT created_at, 'photo', uuid, CAST(kind AS VARCHAR), snapshot
                FROM photo_asset WHERE created_at BETWEEN ? AND ?{w}
                UNION ALL
                SELECT start_at, 'calendar', summary, calendar, snapshot
                FROM calendar_entry WHERE start_at BETWEEN ? AND ?{w}
            )""", [start, end, *p] * 5, "ts")

    # -- Contacts and Calendar ----------------------------------------------
    def address_book(self, search: str | None = None, limit: int = 1000) -> list[dict[str, Any]]:
        """Contacts cards (people and organisations), alphabetical."""
        return self.rows(self.address_book_query(search), limit)

    def address_book_query(self, search: str | None = None) -> Query:
        w, p = self._snap()
        cond, params = "", []
        if search:
            cond = " AND (display_name ILIKE ? OR organization ILIKE ? OR array_to_string(emails, ' ') ILIKE ?)"
            params = [f"%{search}%"] * 3
        return Query(f"""SELECT uid, kind, display_name, organization, job_title, emails, phones, groups,
                                birthday, modified_at, is_me, source, snapshot
                         FROM contact WHERE true{cond}{w}""", params + p, "lower(display_name) NULLS LAST")

    def contact(self, uid: str) -> dict[str, Any] | None:
        """One Contacts card with all its labelled details."""
        w, p = self._snap()
        rows = self.sql(f"SELECT * FROM contact WHERE uid = ?{w} ORDER BY snapshot DESC LIMIT 1", [uid, *p])
        return rows[0] if rows else None

    def calendar_entries(self, start: str, end: str, limit: int = 2000) -> list[dict[str, Any]]:
        """Calendar events (repeating ones at each occurrence) between two times."""
        return self.rows(self.calendar_entries_query(start, end), limit)

    def calendar_entries_query(self, start: str, end: str) -> Query:
        w, p = self._snap()
        return Query(f"""SELECT start_at, end_at, all_day, summary, calendar, location, attendee_count,
                                repeats, event_pk, snapshot
                         FROM calendar_entry WHERE start_at BETWEEN ? AND ?{w}""", [start, end, *p], "start_at")

    def calendar_event(self, pk: int, snapshot: str | None = None) -> dict[str, Any] | None:
        snap = snapshot or self.snapshot
        cond, params = (" AND snapshot = ?", [snap]) if snap else ("", [])
        rows = self.sql(f"SELECT * FROM calendar_event WHERE pk = ?{cond} ORDER BY snapshot DESC LIMIT 1",
                        [pk, *params])
        return rows[0] if rows else None

    def calendars(self) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"""SELECT store, calendar, count(*) FILTER (kind = 'event') AS events,
                                   count(*) FILTER (kind = 'reminder') AS reminders,
                                   min(start_at) AS first, max(start_at) AS last
                            FROM calendar_event WHERE true{w} GROUP BY 1, 2 ORDER BY events DESC""", p)

    # -- search -------------------------------------------------------------
    @property
    def has_search_index(self) -> bool:
        if getattr(self, "_fts", None) is None:
            ok = bool(self.sql("SELECT count(*) AS n FROM duckdb_schemas() WHERE schema_name = ?",
                               [search.INDEX_SCHEMA])[0]["n"])
            if ok:
                try:
                    self.con.execute("LOAD fts")
                except Exception:  # noqa: BLE001 - extension not installed on this machine
                    ok = False
            self._fts = ok
        return self._fts

    def search_query(self, text: str, source: str | None = None) -> Query:
        """Matches for ``text`` across every source.

        Free words are ranked by the full-text index (BM25, stemmed: 'meeting'
        finds 'meetings'; without an index every word must appear as a
        substring). Field terms filter on structured values, see
        ``applekg.search`` for the syntax: ``bundle_id:ghostty``,
        ``bundle_id=com.apple.mail``, ``face_count>=10``, ``ts>2026-12-01``,
        ``source:biome``. With only field terms, results are newest first."""
        text, filters = search.parse(text)
        fsql, fparams = search.filter_sql(filters, "d")
        w, p = self._snap("d")
        cond, params = fsql, list(fparams)
        if source:
            cond, params = cond + " AND d.source = ?", params + [source]
        cols = "d.source, d.title, d.ts, d.body, d.fields, d.ref, d.snapshot"
        if not text:
            return Query(f"SELECT {cols}, NULL::DOUBLE AS score FROM search_doc d WHERE true{cond}{w}",
                         params + p, "ts DESC NULLS LAST")
        if self.has_search_index:
            return Query(f"""SELECT * FROM (
                                 SELECT {cols}, {search.INDEX_SCHEMA}.match_bm25(d.doc_id, ?) AS score
                                 FROM search_doc d WHERE true{cond}{w}) WHERE score IS NOT NULL""",
                         [text, *params, *p], "score DESC, ts DESC NULLS LAST")
        words = [x for x in text.split() if x]
        like = "".join(" AND (d.body ILIKE ? OR d.title ILIKE ?)" for _ in words)
        return Query(f"SELECT {cols}, NULL::DOUBLE AS score FROM search_doc d WHERE true{like}{cond}{w}",
                     [v for x in words for v in (f"%{x}%", f"%{x}%")] + params + p, "ts DESC NULLS LAST")

    def search(self, text: str, source: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
        return self.rows(self.search_query(text, source), limit)

    def search_fields(self, source: str | None = None) -> list[str]:
        """Field names usable in search filters (from a sample of documents)."""
        cur = self.con.cursor()
        try:
            return search.field_names(cur, source)
        finally:
            cur.close()

    def search_sources(self) -> list[dict[str, Any]]:
        w, p = self._snap()
        return self.sql(f"SELECT source, count(*) AS docs FROM search_doc WHERE true{w} GROUP BY 1 ORDER BY 2 DESC", p)

    def search_item(self, source: str, ref: str, snapshot: str) -> dict[str, Any] | None:
        """The full row behind a search hit (raw payload columns left out)."""
        table, key = search.TARGETS[source]
        rows = self.sql(f"SELECT * FROM {table} WHERE snapshot = ? AND {key} = ? LIMIT 1", [snapshot, ref])
        if not rows:
            return None
        return {k: v for k, v in rows[0].items() if k not in ("payload", "content")}

    # -- Biome Sets ---------------------------------------------------------
    def set_items(self, set_name: str, source: str | None = None, live_only: bool = True,
                  limit: int = 100) -> list[dict[str, Any]]:
        return self.rows(self.set_items_query(set_name, source, live_only), limit)

    def set_items_query(self, set_name: str, source: str | None = None, live_only: bool = True) -> Query:
        w, p = self._snap()
        cond = " AND source_identifier = ?" if source else ""
        params = [set_name] + ([source] if source else []) + p
        live = " AND deleted_at IS NULL" if live_only else ""
        return Query(f"""SELECT set_key, written_at, deleted_at, content_decoded, metacontent_decoded, fields
                         FROM biome_set_item WHERE set_name = ?{cond}{w}{live}""", params, "written_at DESC")
