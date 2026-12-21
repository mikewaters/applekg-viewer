"""A browser viewer for the master store (NiceGUI).

    uv run applekg view --mock      # fake data (mock/applekg-mock.duckdb), safe to screenshot
    uv run applekg view             # your real store, data/applekg.duckdb

It binds to 127.0.0.1 only and opens the store read-only.
"""

from __future__ import annotations

import json
from contextlib import contextmanager
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Iterator

from nicegui import ui

from . import known_fields
from .api import AppleData

MAX_CELL = 140


# ------------------------------------------------------------------ helpers --
def cell(v: Any) -> Any:
    if v is None:
        return ""
    if isinstance(v, datetime):
        return v.strftime("%Y-%m-%d %H:%M")
    if isinstance(v, (bytes, bytearray, memoryview)):
        return f"<{len(bytes(v))} bytes>"
    if isinstance(v, list) and all(isinstance(x, str) for x in v):
        v = ", ".join(v)
    elif isinstance(v, (dict, list)):
        v = json.dumps(v, default=str)
    if isinstance(v, str) and len(v) > MAX_CELL:
        return v[:MAX_CELL] + "…"
    if isinstance(v, float):
        return round(v, 4)
    return v


def pretty(v: Any) -> str:
    if isinstance(v, str):
        try:
            v = json.loads(v)
        except ValueError:
            return v
    return json.dumps(v, indent=2, default=str, ensure_ascii=False)


def grid(rows: list[dict], on_click: Callable[[dict], None] | None = None, page: int = 15,
         columns: list[str] | None = None, wrap: bool = True) -> ui.table:
    """A table for any list of dicts. on_click receives the original row."""
    cols = columns or (list(rows[0].keys()) if rows else [])
    shown = [{"_i": i, **{c: cell(r.get(c)) for c in cols}} for i, r in enumerate(rows)]
    t = ui.table(
        columns=[{"name": c, "label": c, "field": c, "align": "left", "sortable": True,
                  "classes": "whitespace-nowrap" if c in ("ts", "start_at", "written_at", "first", "last") else ""}
                 for c in cols],
        rows=shown, row_key="_i", pagination=page,
    ).props("dense flat bordered" + (" wrap-cells" if wrap else "")).classes("w-full")
    if on_click:
        t.on("rowClick", lambda e: on_click(rows[e.args[1]["_i"]]), [[], ["_i"], None])
        t.classes("cursor-pointer")
    return t


@contextmanager
def modal(title: str, width: str = "64rem") -> Iterator[ui.dialog]:
    """A dialog with a title bar and close button; its body scrolls."""
    with ui.dialog() as d, ui.card().classes(f"w-[{width}] max-w-[95vw] max-h-[90vh] no-wrap"):
        with ui.row().classes("w-full items-center no-wrap"):
            ui.label(title).classes("text-lg font-medium")
            ui.space()
            ui.button(icon="close", on_click=d.close).props("flat round dense")
        with ui.column().classes("w-full overflow-auto min-h-0"):
            yield d
    d.open()


def json_dialog(title: str, value: Any) -> None:
    with modal(title, "56rem"):
        ui.code(pretty(value), language="json").classes("w-full")


def stat(label: str, value: int) -> None:
    with ui.card().classes("min-w-[10rem]").props("flat bordered"):
        ui.label(f"{value:,}").classes("text-2xl font-semibold")
        ui.label(label).classes("text-sm text-gray-500")


def _day(v: Any) -> str:
    return v.strftime("%Y-%m-%d") if isinstance(v, (datetime, date)) else str(v)


# ------------------------------------------------------------------- the app --
class Viewer:
    def __init__(self, data: AppleData, db: Path):
        self.d = data
        self.db = db

    def build(self) -> None:
        d = self.d
        mock = d.is_mock
        with ui.header().classes("items-center gap-4 " + ("bg-amber-700" if mock else "bg-slate-800")):
            ui.label("applekg viewer").classes("text-lg font-semibold")
            if mock:
                ui.badge("MOCK DATA", color="white").props("text-color=amber-9")
            ui.space()
            snaps = ["(all)"] + [s["snapshot"] for s in d.snapshots()]
            ui.select(snaps, value="(all)", on_change=self._set_snapshot).props(
                "dense dark standout").classes("w-56")
            ui.label(str(self.db)).classes("text-xs opacity-70")

        with ui.tabs().classes("w-full") as tabs:
            names = ["Overview", "People", "Contacts", "Calendar", "Graph", "Activity", "Biome", "Photos", "SQL"]
            tab = {n: ui.tab(n) for n in names}
        with ui.tab_panels(tabs, value=tab["Overview"]).classes("w-full"):
            for n, fn in [("Overview", self.overview), ("People", self.people), ("Contacts", self.contacts),
                          ("Calendar", self.calendar), ("Graph", self.graph),
                          ("Activity", self.activity), ("Biome", self.biome), ("Photos", self.photos),
                          ("SQL", self.sql)]:
                with ui.tab_panel(tab[n]):
                    fn()

    def _set_snapshot(self, e) -> None:
        self.d.snapshot = None if e.value == "(all)" else e.value
        for r in (self.overview, self.people, self.contacts, self.graph, self.biome, self.photos):
            r.refresh()
        self.activity_body.refresh()
        self.calendar_body.refresh()

    # ---------------------------------------------------------- overview
    @ui.refreshable
    def overview(self) -> None:
        d = self.d
        o = d.overview()
        with ui.row().classes("gap-3 flex-wrap"):
            for k, label in [("kg_entity", "graph entities"), ("kg_edge", "graph edges"),
                             ("biome_record", "Biome records"), ("biome_set_item", "Biome Set items"),
                             ("interaction", "interactions"), ("kc_event", "knowledgeC events"),
                             ("photo_asset", "photos"), ("photo_person", "Photos people"),
                             ("contact", "contacts"), ("calendar_event", "calendar items"),
                             ("mirrored_tables", "mirrored tables")]:
                stat(label, o[k])
        a, b = d.time_range()
        if a and b:
            rows = d.activity_by_day(str(a), str(b))
            ui.label(f"Activity per day, {_day(a)} to {_day(b)}").classes("text-base font-medium mt-4")
            ui.echart({
                "tooltip": {"trigger": "axis"}, "legend": {},
                "xAxis": {"type": "category", "data": [_day(r["day"]) for r in rows]},
                "yAxis": {"type": "value"},
                "series": [{"name": n, "type": "bar", "stack": "a", "data": [r[k] for r in rows]}
                           for k, n in [("app_switches", "app switches"), ("interactions", "messages"),
                                        ("photos", "photos"), ("events", "calendar events")]],
            }).classes("w-full h-72")
        with ui.row().classes("w-full gap-4 no-wrap"):
            with ui.column().classes("w-1/2"):
                ui.label("Biome streams").classes("font-medium")
                grid(d.streams()[:10], columns=["stream", "records", "written", "last"], page=10)
            with ui.column().classes("w-1/2"):
                ui.label("Biome Sets").classes("font-medium")
                grid(d.sets()[:10], columns=["set_name", "source", "items", "live"], page=10)

    # ---------------------------------------------------------- people
    @ui.refreshable
    def people(self) -> None:
        rows = self.d.people()
        sources = sorted({r["source"] for r in rows})
        state = {"q": "", "src": sources}

        @ui.refreshable
        def table() -> None:
            q = state["q"].lower()
            shown = [r for r in rows if r["source"] in state["src"]
                     and (not q or q in (r["display_name"] or "").lower() or q in (r["key"] or "").lower())]
            ui.label(f"{len(shown):,} of {len(rows):,} person mentions").classes("text-sm text-gray-500")
            grid(shown, on_click=self._open_person, columns=["display_name", "source", "weight", "key", "snapshot"],
                 page=20)

        with ui.row().classes("items-center gap-4"):
            ui.input("Search", on_change=lambda e: (state.update(q=e.value or ""), table.refresh())).props(
                "clearable dense").classes("w-72")
            ui.select(sources, value=sources, multiple=True, label="Sources",
                      on_change=lambda e: (state.update(src=e.value), table.refresh())).props(
                "dense use-chips").classes("w-96")
        table()

    def _open_person(self, r: dict) -> None:
        if r["source"] == "graph":
            self._entity_dialog(int(r["key"]))
        elif r["source"] == "contacts":
            self._contact_dialog(r["key"])
        else:
            json_dialog(r["display_name"] or r["key"], r)

    # ---------------------------------------------------------- contacts
    @ui.refreshable
    def contacts(self) -> None:
        state = {"q": ""}

        @ui.refreshable
        def table() -> None:
            rows = self.d.address_book(state["q"] or None)
            ui.label(f"{len(rows):,} cards").classes("text-sm text-gray-500")
            grid(rows, on_click=lambda r: self._contact_dialog(r["uid"]), page=20,
                 columns=["display_name", "kind", "organization", "job_title", "emails", "phones", "groups"])

        ui.input("Search name, organisation or email",
                 on_change=lambda e: (state.update(q=e.value or ""), table.refresh())).props(
            "clearable dense").classes("w-96")
        table()

    def _contact_dialog(self, uid: str) -> None:
        c = self.d.contact(uid)
        if not c:
            ui.notify("Not in this snapshot")
            return
        details = json.loads(c["details"] or "{}")
        with modal(c["display_name"] or uid, "48rem"):
            facts = {k: cell(c[k]) for k in ("kind", "organization", "department", "job_title", "nickname",
                                              "birthday", "groups", "created_at", "modified_at", "source")
                     if c.get(k) not in (None, "", [])}
            if c.get("is_me"):
                ui.badge("This is the me card")
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1"):
                for k, v in facts.items():
                    ui.label(k.replace("_", " ")).classes("text-gray-500")
                    ui.label(str(v))
            for part in ("emails", "phones", "addresses", "urls", "related", "social"):
                items = details.get(part) or []
                if items:
                    ui.label(part).classes("font-medium mt-2")
                    grid(items, page=10)
            ui.label("Calendar events with this person").classes("font-medium mt-2")
            emails = [e.lower() for e in (c.get("emails") or [])]
            w, p = self.d._snap()
            evs = self.d.sql(f"""SELECT start_at, summary, calendar FROM calendar_event, unnest(CAST(attendees AS JSON[])) a(x)
                                 WHERE lower(x->>'email') IN (SELECT unnest(?)){w}
                                 ORDER BY start_at DESC LIMIT 50""", [emails, *p]) if emails else []
            if evs:
                grid(evs, page=10)
            else:
                ui.label("None found").classes("text-sm text-gray-500")

    # ---------------------------------------------------------- calendar
    def calendar(self) -> None:
        today = (self.d.time_range()[1] or datetime.now()).date()
        self.cal_range = {"from": str(today - timedelta(days=7)), "to": str(today + timedelta(days=21))}
        with ui.row().classes("items-center gap-4"):
            ui.input("From", value=self.cal_range["from"],
                     on_change=lambda e: (self.cal_range.update({"from": e.value}), self.calendar_body.refresh())
                     ).props("type=date dense")
            ui.input("To", value=self.cal_range["to"],
                     on_change=lambda e: (self.cal_range.update({"to": e.value}), self.calendar_body.refresh())
                     ).props("type=date dense")
        self.calendar_body()

    @ui.refreshable
    def calendar_body(self) -> None:
        start, end_day = self.cal_range["from"], self.cal_range["to"]
        if not (start and end_day):
            return
        end = str(date.fromisoformat(end_day) + timedelta(days=1))
        with ui.row().classes("w-full no-wrap gap-4"):
            with ui.column().classes("w-2/3"):
                rows = self.d.calendar_entries(start, end)
                ui.label(f"{len(rows)} events; click one for details").classes("font-medium")
                grid(rows, on_click=lambda r: self._event_dialog(r["event_pk"], r["snapshot"]), page=20,
                     columns=["start_at", "end_at", "summary", "calendar", "location", "attendee_count", "repeats"],
                     wrap=False)
            with ui.column().classes("w-1/3"):
                ui.label("Calendars").classes("font-medium")
                grid(self.d.calendars(), columns=["store", "calendar", "events", "reminders"], page=20)

    def _event_dialog(self, pk: int, snapshot: str) -> None:
        e = self.d.calendar_event(pk, snapshot)
        if not e:
            return
        with modal(e["summary"] or "(no title)", "52rem"):
            facts = {k: cell(e[k]) for k in ("kind", "start_at", "end_at", "start_tz", "all_day", "calendar", "store",
                                              "location", "location_address", "organizer", "has_recurrences",
                                              "conference_url", "url", "created_at", "modified_at", "due_at",
                                              "completed_at") if e.get(k) not in (None, "")}
            with ui.grid(columns=2).classes("gap-x-6 gap-y-1"):
                for k, v in facts.items():
                    ui.label(k.replace("_", " ")).classes("text-gray-500")
                    ui.label(str(v))
            if e.get("description"):
                ui.label("Notes").classes("font-medium mt-2")
                ui.label(e["description"]).classes("whitespace-pre-wrap text-sm")
            attendees = json.loads(e["attendees"] or "[]")
            if attendees:
                ui.label("Attendees").classes("font-medium mt-2")
                grid(attendees, page=15)

    # ---------------------------------------------------------- graph
    @ui.refreshable
    def graph(self) -> None:
        classes = self.d.classes()
        opts = {c["class_code"]: f'{c["class_label"] or c["class_code"]} ({c["entities"]})' for c in classes if c["class_code"]}
        state = {"cls": None, "q": ""}

        @ui.refreshable
        def table() -> None:
            rows = self.d.entities(state["cls"], state["q"] or None)
            grid(rows, on_click=lambda r: self._entity_dialog(r["entity"]), page=20)

        with ui.row().classes("items-center gap-4"):
            ui.select(opts, label="Class", clearable=True,
                      on_change=lambda e: (state.update(cls=e.value), table.refresh())).props("dense").classes("w-72")
            ui.input("Name or id", on_change=lambda e: (state.update(q=e.value or ""), table.refresh())).props(
                "clearable dense").classes("w-72")
        table()

    def _entity_dialog(self, entity: int) -> None:
        info = self.d.entity(entity)
        name = next((f["object"] for f in info["facts"] if f["predicate"] == "PS33"), None)
        with modal(f"{name or 'Unnamed'}  ·  entity {entity}") as dlg:
            ui.label("Facts").classes("font-medium")
            grid(info["facts"], columns=["predicate", "predicate_label", "object", "confidence", "ts"], page=10)
            ui.label("Relationships").classes("font-medium mt-2")

            def follow(r: dict) -> None:
                if r.get("target_entity"):
                    dlg.close()
                    self._entity_dialog(int(r["target_entity"]))

            grid(info["edges"], on_click=follow,
                 columns=["predicate", "predicate_label", "qualifiers", "target_entity", "confidence"], page=10)
            ui.label("Click a relationship with a target to open it.").classes("text-xs text-gray-500")

    # ---------------------------------------------------------- activity
    def activity(self) -> None:
        a, b = self.d.time_range()
        end = (b or datetime.now()).date()
        self.range = {"from": str(end - timedelta(days=6)), "to": str(end)}
        with ui.row().classes("items-center gap-4"):
            ui.input("From", value=self.range["from"],
                     on_change=lambda e: (self.range.update({"from": e.value}), self.activity_body.refresh())
                     ).props("type=date dense")
            ui.input("To", value=self.range["to"],
                     on_change=lambda e: (self.range.update({"to": e.value}), self.activity_body.refresh())
                     ).props("type=date dense")
            if a:
                ui.label(f"Data from {_day(a)} to {_day(b)}").classes("text-sm text-gray-500")
        self.activity_body()

    @ui.refreshable
    def activity_body(self) -> None:
        start = self.range["from"]
        end = str(date.fromisoformat(self.range["to"]) + timedelta(days=1)) if self.range["to"] else None
        if not (start and end):
            return
        apps = self.d.top_apps(start, end)
        with ui.row().classes("w-full no-wrap gap-4"):
            with ui.column().classes("w-2/5"):
                ui.label("Most-switched-to apps").classes("font-medium")
                ui.echart({
                    "tooltip": {}, "grid": {"left": 190, "top": 10, "bottom": 30},
                    "xAxis": {"type": "value"},
                    "yAxis": {"type": "category", "inverse": True, "data": [r["bundle_id"] for r in apps]},
                    "series": [{"type": "bar", "data": [r["switches"] for r in apps]}],
                }).classes("w-full h-96")
            with ui.column().classes("w-3/5"):
                ui.label("Timeline").classes("font-medium")
                grid(self.d.timeline(start, end, limit=2000), page=15, wrap=False)

    # ---------------------------------------------------------- biome
    @ui.refreshable
    def biome(self) -> None:
        with ui.tabs() as sub:
            s_tab, set_tab = ui.tab("Streams"), ui.tab("Sets")
        with ui.tab_panels(sub, value=s_tab).classes("w-full"):
            with ui.tab_panel(s_tab):
                ui.label("Click a stream to see its latest records; click a record for its decoded JSON.").classes(
                    "text-sm text-gray-500")
                grid(self.d.streams(), on_click=self._stream_dialog, page=15)
            with ui.tab_panel(set_tab):
                ui.label("Click a set to see its items.").classes("text-sm text-gray-500")
                grid(self.d.sets(), on_click=self._set_dialog, page=15)

    def _stream_dialog(self, r: dict) -> None:
        stream = r["stream"]
        recs = self.d.stream_records(stream, state=None)
        for x in recs:  # the field names we know (known_fields.py), next to the raw JSON
            x["fields"] = known_fields.named(stream, json.loads(x["decoded"])) if x["decoded"] else None
        cols = ["ts", "origin", "state", "fields", "decoded"] if known_fields.STREAMS.get(stream) else \
            ["ts", "origin", "device", "state", "crc_ok", "decoded"]
        with modal(f"{stream}: latest {len(recs)} records", "76rem"):
            grid(recs, columns=cols, page=12,
                 on_click=lambda x: json_dialog(f"{stream} at {cell(x['ts'])}", x["decoded"]))

    def _set_dialog(self, r: dict) -> None:
        name = r["set_name"]
        items = self.d.set_items(name, source=r["source"], live_only=False, limit=300)
        for x in items:
            x["content"] = known_fields.named_set(name, "content",
                                                  (json.loads(x["content_decoded"] or "null") or {}).get("value"))
        with modal(f"{name} {('@ ' + r['source']) if r['source'] else ''}: {len(items)} items", "76rem"):
            grid(items, page=12, columns=["written_at", "deleted_at", "set_key", "content", "fields"],
                 on_click=lambda x: json_dialog(name, {
                     "content": json.loads(x["content_decoded"] or "null"),
                     "metacontent": json.loads(x["metacontent_decoded"] or "null"),
                     "fields": json.loads(x["fields"] or "null")}))

    # ---------------------------------------------------------- photos
    @ui.refreshable
    def photos(self) -> None:
        d = self.d
        w, p = d._snap()
        with ui.row().classes("w-full no-wrap gap-4"):
            with ui.column().classes("w-1/2"):
                ui.label("Moments").classes("font-medium")
                grid(d.moments(), columns=["start_at", "title", "asset_count", "latitude", "longitude"], page=15)
            with ui.column().classes("w-1/2"):
                ui.label("People by face count").classes("font-medium")
                grid(d.sql(f"""SELECT coalesce(nullif(full_name, ''), '(unnamed)') AS name, face_count, verified_type,
                                      md_id FROM photo_person WHERE merge_target_pk IS NULL{w}
                               ORDER BY face_count DESC LIMIT 300""", p), page=15)

    # ---------------------------------------------------------- SQL
    def sql(self) -> None:
        tables = self.d.tables()
        with ui.row().classes("w-full no-wrap gap-4"):
            with ui.column().classes("w-64 shrink-0"):
                ui.label("Tables and views").classes("font-medium")
                with ui.scroll_area().classes("h-[32rem] border rounded"):
                    for t in tables:
                        name = t["name"] if t["schema"] == "main" else f'{t["schema"]}.{t["name"]}'
                        ui.label(name + ("  (view)" if t["type"] == "VIEW" else "")).classes(
                            "text-xs cursor-pointer hover:underline").on(
                            "click", lambda n=name: (editor.set_value(f"SELECT * FROM {n} LIMIT 100"), run()))
            with ui.column().classes("grow"):
                editor = ui.textarea(value="SELECT class_label, count(*) FROM kg_entity GROUP BY 1 ORDER BY 2 DESC").props(
                    "outlined autogrow").classes("w-full font-mono")
                with ui.row().classes("items-center"):
                    ui.button("Run", on_click=lambda: run()).props("unelevated")
                    status = ui.label().classes("text-sm text-gray-500")
                out = ui.column().classes("w-full")

        def run() -> None:
            out.clear()
            try:
                rows = self.d.sql(editor.value, limit=1000)
            except Exception as e:  # show DuckDB errors to the user
                status.set_text("")
                with out:
                    ui.label(str(e)).classes("text-red-600 whitespace-pre-wrap font-mono text-sm")
                return
            status.set_text(f"{len(rows)} rows" + (" (first 1000)" if len(rows) == 1000 else ""))
            with out:
                grid(rows, on_click=lambda r: json_dialog("Row", r), page=20, wrap=False)


def run(db: Path, host: str = "127.0.0.1", port: int = 8765, show: bool = True) -> None:
    data = AppleData(db)

    @ui.page("/")
    def index() -> None:
        Viewer(data, db).build()

    ui.run(host=host, port=port, title="applekg viewer" + (" (mock)" if data.is_mock else ""),
           show=show, reload=False, favicon="🍎")
