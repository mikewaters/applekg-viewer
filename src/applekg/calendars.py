"""Calendar (Calendar.sqlitedb, plain SQLite with ROWID keys).

``~/Library/Group Containers/group.com.apple.calendar/Calendar.sqlitedb``.

    Store            an account (iCloud, Exchange, local, subscribed ...)
    Calendar         a calendar in a store: title, colour, type
    CalendarItem     events and reminders (entity_type 2 = event, 3 = reminder):
                     summary, description, start/end (Cocoa seconds, with tz;
                     all-day items use floating time), calendar_id, location_id,
                     organizer_id, status, availability, has_recurrences, url,
                     conference_url, creation/last_modified
    Location         title, address, latitude, longitude
    Participant      attendees: owner_id -> item, identity_id -> Identity,
                     email, phone, status, role, is_self
    Identity         display_name, address, first/last name (rowid key)
    OccurrenceCache  expanded occurrences of events in a window around today
                     (event_id, occurrence_start_date, occurrence_end_date)
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any

from . import codec, coredata
from .snapshot import open_readonly

ENTITY_TYPE = {2: "event", 3: "reminder"}
STATUS = {0: "none", 1: "confirmed", 2: "tentative", 3: "cancelled"}


@dataclass
class CalendarEvent:
    pk: int
    uuid: str | None
    entity_type: int | None
    kind: str | None
    summary: str | None
    description: str | None
    start: datetime | None
    end: datetime | None
    start_tz: str | None
    all_day: bool
    calendar: str | None
    store: str | None
    location: str | None
    location_address: str | None
    latitude: float | None
    longitude: float | None
    status: int | None
    availability: int | None
    has_recurrences: bool
    url: str | None
    conference_url: str | None
    organizer: str | None
    created: datetime | None
    modified: datetime | None
    due: datetime | None
    completed: datetime | None
    attendees: list[dict[str, Any]] = field(default_factory=list)  # {name, email, phone, status, role, is_self}


@dataclass
class Occurrence:
    event_pk: int
    start: datetime | None
    end: datetime | None


def _f(v: Any) -> float | None:
    try:
        return float(v) if v is not None else None
    except (TypeError, ValueError):
        return None


class CalendarStore:
    def __init__(self, db: Path):
        self.con = open_readonly(db)
        self.tables = coredata.tables(self.con)

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> CalendarStore:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    def _rows(self, table: str, wanted: list[str]) -> list[dict[str, Any]]:
        if table not in self.tables:
            return []
        have = set(coredata.columns(self.con, table))
        cols = [c for c in wanted if c in have or c == "ROWID"]
        sel = ", ".join("ROWID" if c == "ROWID" else f'"{c}"' for c in cols)
        out = []
        for r in self.con.execute(f'SELECT {sel} FROM "{table}"'):
            d = dict.fromkeys(wanted)
            d.update(zip(cols, tuple(r)))
            out.append(d)
        return out

    def calendars(self) -> dict[int, dict[str, Any]]:
        stores = {r["ROWID"]: r["name"] for r in self._rows("Store", ["ROWID", "name"])}
        return {r["ROWID"]: {"title": r["title"], "store": stores.get(r["store_id"]), "color": r["color"],
                             "type": r["type"]}
                for r in self._rows("Calendar", ["ROWID", "store_id", "title", "color", "type"])}

    def _participants(self) -> tuple[dict[int, list[dict]], dict[int, str]]:
        idents = {r["ROWID"]: r for r in self._rows("Identity", ["ROWID", "display_name", "address",
                                                                 "first_name", "last_name"])}
        by_item: dict[int, list[dict]] = defaultdict(list)
        names: dict[int, str] = {}
        for p in self._rows("Participant", ["ROWID", "owner_id", "identity_id", "email", "phone_number",
                                             "status", "role", "type", "is_self"]):
            ident = idents.get(p["identity_id"]) or {}
            name = ident.get("display_name") or " ".join(
                x for x in (ident.get("first_name"), ident.get("last_name")) if x) or None
            email = p["email"] or (ident.get("address") or "").removeprefix("mailto:") or None
            names[p["ROWID"]] = name or email
            by_item[p["owner_id"]].append({"name": name, "email": email, "phone": p["phone_number"],
                                           "status": p["status"], "role": p["role"], "type": p["type"],
                                           "is_self": bool(p["is_self"]), "_rowid": p["ROWID"]})
        return by_item, names

    def events(self) -> Iterator[CalendarEvent]:
        cals = self.calendars()
        locs = {r["ROWID"]: r for r in self._rows("Location", ["ROWID", "title", "address", "latitude", "longitude"])}
        people, pnames = self._participants()
        wanted = ["ROWID", "UUID", "entity_type", "summary", "description", "start_date", "start_tz", "end_date",
                  "all_day", "calendar_id", "location_id", "organizer_id", "status", "availability",
                  "has_recurrences", "url", "conference_url", "creation_date", "last_modified", "due_date",
                  "completion_date", "hidden"]
        for r in self._rows("CalendarItem", wanted):
            cal = cals.get(r["calendar_id"]) or {}
            loc = locs.get(r["location_id"]) or {}
            attendees = [{k: v for k, v in a.items() if k != "_rowid"} for a in people.get(r["ROWID"], [])
                         if a["_rowid"] != r["organizer_id"]]
            yield CalendarEvent(
                pk=r["ROWID"], uuid=r["UUID"], entity_type=r["entity_type"],
                kind=ENTITY_TYPE.get(r["entity_type"]), summary=r["summary"], description=r["description"],
                start=codec.cocoa(r["start_date"]), end=codec.cocoa(r["end_date"]), start_tz=r["start_tz"],
                all_day=bool(r["all_day"]), calendar=cal.get("title"), store=cal.get("store"),
                location=loc.get("title"), location_address=loc.get("address"),
                latitude=_f(loc.get("latitude")), longitude=_f(loc.get("longitude")),
                status=r["status"], availability=r["availability"], has_recurrences=bool(r["has_recurrences"]),
                url=r["url"], conference_url=r["conference_url"], organizer=pnames.get(r["organizer_id"]),
                created=codec.cocoa(r["creation_date"]), modified=codec.cocoa(r["last_modified"]),
                due=codec.cocoa(r["due_date"]), completed=codec.cocoa(r["completion_date"]),
                attendees=attendees,
            )

    def occurrences(self) -> Iterator[Occurrence]:
        for r in self._rows("OccurrenceCache", ["event_id", "occurrence_start_date", "occurrence_end_date",
                                                "occurrence_date"]):
            start = r["occurrence_start_date"] if r["occurrence_start_date"] is not None else r["occurrence_date"]
            yield Occurrence(r["event_id"], codec.cocoa(start), codec.cocoa(r["occurrence_end_date"]))
