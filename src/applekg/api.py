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

from pathlib import Path
from typing import Any

import duckdb

from . import store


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

    def stream_records(self, stream: str, state: str | None = "Written", limit: int = 200) -> list[dict[str, Any]]:
        w, p = self._snap()
        st = " AND state = ?" if state else ""
        return self.sql(f"""SELECT ts, origin, device, state, crc_ok, decoded FROM biome_record
                            WHERE stream = ?{st}{w} ORDER BY ts DESC LIMIT ?""",
                        [stream] + ([state] if state else []) + p + [limit])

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
        w, p = self._snap()
        cond, params = "", []
        if class_code:
            cond += " AND class_code = ?"
            params.append(class_code)
        if search:
            cond += " AND (name ILIKE ? OR CAST(entity AS VARCHAR) LIKE ?)"
            params += [f"%{search}%", f"%{search}%"]
        return self.sql(f"""SELECT entity, class_label, name, is_current_user, simple_facts FROM kg_entity
                            WHERE true{cond}{w} ORDER BY name NULLS LAST, entity LIMIT ?""", params + p + [limit])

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
        w, p = self._snap()
        return self.sql(f"""SELECT start_at, end_at, title, asset_count, latitude, longitude FROM photo_moment
                            WHERE true{w} ORDER BY start_at DESC LIMIT ?""", p + [limit])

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
        w, p = self._snap()
        return self.sql(f"""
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
            ) ORDER BY ts LIMIT ?""", [start, end, *p] * 5 + [limit])

    # -- Contacts and Calendar ----------------------------------------------
    def address_book(self, search: str | None = None, limit: int = 1000) -> list[dict[str, Any]]:
        """Contacts cards (people and organisations), alphabetical."""
        w, p = self._snap()
        cond, params = "", []
        if search:
            cond = " AND (display_name ILIKE ? OR organization ILIKE ? OR array_to_string(emails, ' ') ILIKE ?)"
            params = [f"%{search}%"] * 3
        return self.sql(f"""SELECT uid, kind, display_name, organization, job_title, emails, phones, groups,
                                   birthday, modified_at, is_me, source, snapshot
                            FROM contact WHERE true{cond}{w}
                            ORDER BY lower(display_name) NULLS LAST LIMIT ?""", params + p + [limit])

    def contact(self, uid: str) -> dict[str, Any] | None:
        """One Contacts card with all its labelled details."""
        w, p = self._snap()
        rows = self.sql(f"SELECT * FROM contact WHERE uid = ?{w} ORDER BY snapshot DESC LIMIT 1", [uid, *p])
        return rows[0] if rows else None

    def calendar_entries(self, start: str, end: str, limit: int = 2000) -> list[dict[str, Any]]:
        """Calendar events (repeating ones at each occurrence) between two times."""
        w, p = self._snap()
        return self.sql(f"""SELECT start_at, end_at, all_day, summary, calendar, location, attendee_count,
                                   repeats, event_pk, snapshot
                            FROM calendar_entry WHERE start_at BETWEEN ? AND ?{w}
                            ORDER BY start_at LIMIT ?""", [start, end, *p, limit])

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

    # -- Biome Sets ---------------------------------------------------------
    def set_items(self, set_name: str, source: str | None = None, live_only: bool = True,
                  limit: int = 100) -> list[dict[str, Any]]:
        w, p = self._snap()
        cond = " AND source_identifier = ?" if source else ""
        params = [set_name] + ([source] if source else []) + p + [limit]
        live = " AND deleted_at IS NULL" if live_only else ""
        return self.sql(f"""SELECT set_key, written_at, deleted_at, content_decoded, metacontent_decoded, fields
                            FROM biome_set_item WHERE set_name = ?{cond}{w}{live}
                            ORDER BY written_at DESC LIMIT ?""", params)
