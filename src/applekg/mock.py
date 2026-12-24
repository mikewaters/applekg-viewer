"""A fake master store: the real schema filled with invented data.

Use it to develop and test tools (the viewer especially) without real
personal data on screen. Everything here is generated from a fixed seed:
names come from a list of made-up people, app ids are public Apple and
third-party bundle ids, places are random points around a fictional town.

    uv run applekg mock                 # -> mock/applekg-mock.duckdb
    uv run applekg view --mock          # browse it
"""

from __future__ import annotations

import json
import random
import uuid
from datetime import datetime, timedelta, timezone
from pathlib import Path

from . import store

MOCK_DB = Path(__file__).resolve().parents[2] / "mock" / "applekg-mock.duckdb"
USER_SNAP = "20990101T000000Z"
SYS_SNAP = "20990101T000100Z"
NOW = datetime(2099, 1, 1, tzinfo=timezone.utc)

FIRST = ["Avery", "Blake", "Casey", "Devon", "Emerson", "Finley", "Harper", "Jordan", "Kendall",
         "Logan", "Morgan", "Parker", "Quinn", "Reese", "Riley", "Rowan", "Sawyer", "Skyler",
         "Taylor", "Tatum"]
LAST = ["Applewood", "Brightwater", "Copperfield", "Dunmore", "Elderberry", "Fernsby", "Glenhollow",
        "Hartwell", "Ironside", "Juniper", "Kettleby", "Larkspur", "Mossgrove", "Northcott"]
ORGS = ["Example Corp", "Sample Robotics", "Fictional Bakery", "Placeholder Bank", "Mockingbird Studio",
        "Test Kitchen Co", "Dummy Airlines"]
RELATIONS = ["mother", "father", "sibling", "partner", "friend", "coworker", "manager", "child"]
APPS = [
    ("com.apple.Safari", "Safari"), ("com.apple.mail", "Mail"), ("com.apple.MobileSMS", "Messages"),
    ("com.apple.Notes", "Notes"), ("com.apple.reminders", "Reminders"), ("com.apple.iCal", "Calendar"),
    ("com.apple.Photos", "Photos"), ("com.apple.Music", "Music"), ("com.apple.podcasts", "Podcasts"),
    ("com.apple.finder", "Finder"), ("com.apple.Terminal", "Terminal"), ("com.apple.dt.Xcode", "Xcode"),
    ("com.microsoft.VSCode", "Visual Studio Code"), ("com.tinyspeck.slackmacgap", "Slack"),
    ("com.spotify.client", "Spotify"), ("org.mozilla.firefox", "Firefox"), ("com.figma.Desktop", "Figma"),
    ("md.obsidian", "Obsidian"),
]
APP_WEIGHTS = [20, 14, 12, 6, 4, 5, 4, 6, 2, 5, 10, 8, 12, 9, 5, 3, 2, 4]
HOME = (47.6, -122.3)   # an arbitrary city centre; points are jittered around it


def _ts(days_ago: float) -> datetime:
    return NOW - timedelta(days=days_ago)


def _u(rng: random.Random) -> str:
    return str(uuid.UUID(int=rng.getrandbits(128), version=4)).upper()


def _insert_dicts(con, table: str, dicts: list[dict]) -> int:
    cols = [r[0] for r in con.execute(f"DESCRIBE {table}").fetchall()]
    return store._insert(con, table, [tuple(d.get(c) for c in cols) for d in dicts]) if dicts else 0


def _person_name(rng: random.Random) -> str:
    return f"{rng.choice(FIRST)} {rng.choice(LAST)}"


def build(path: Path = MOCK_DB, seed: int = 7, days: int = 21) -> dict[str, int]:
    """Create (or replace) the mock store. Returns rows per table."""
    rng = random.Random(seed)
    path.parent.mkdir(parents=True, exist_ok=True)
    for p in (path, path.with_suffix(path.suffix + ".wal")):
        p.unlink(missing_ok=True)
    con = store.connect(path)
    counts: dict[str, int] = {}

    def put(table: str, dicts: list[dict]) -> None:
        counts[table] = counts.get(table, 0) + _insert_dicts(con, table, dicts)

    # ---------------------------------------------------------- catalog
    put("snapshot", [
        {"snapshot": USER_SNAP, "created_utc": USER_SNAP, "host_os": "macOS 99.0 (mock)", "hardware": "MockBook",
         "groups": "intelligence_platform,biome,knowledge,photos,contacts,calendar", "ingested_at": NOW},
        {"snapshot": SYS_SNAP, "created_utc": SYS_SNAP, "host_os": "macOS 99.0 (mock)", "hardware": "MockBook",
         "groups": "coreduet_system,biome_system", "ingested_at": NOW},
    ])
    put("source_file", [
        {"snapshot": USER_SNAP, "grp": g, "relpath": r, "bytes": rng.randint(10_000, 50_000_000),
         "mtime": _ts(rng.random()), "kind": k}
        for g, r, k in [("intelligence_platform", "graph.db", "sqlite"), ("intelligence_platform", "ontology.db", "sqlite"),
                        ("biome", "streams/restricted/App.InFocus/local/1", "segb2"),
                        ("biome", "sets/Default/App.InstalledApp/Database/Set.db", "sqlite"),
                        ("knowledge", "knowledgeC.db", "sqlite"), ("photos", "Photos.sqlite", "sqlite")]
    ])

    # ---------------------------------------------------------- knowledge graph
    labels = {"SB104": "person", "SB10": "organization", "SB144": "software", "CS165": "phone number",
              "SB55": "location"}
    preds = {"PS1": "is-a", "PS33": "name", "PS72": "identifier", "PS102": "same-as",
             "PS520": "has contact information", "PS598": "has association", "PS194": "published by",
             "PS407": "phone value", "PS45": "employer", "nm_isCurrentUser": "is current user",
             "nm_confidence": "confidence"}
    put("kg_label", [{"snapshot": USER_SNAP, "code": c, "kind": "class", "label": l} for c, l in labels.items()]
        + [{"snapshot": USER_SNAP, "code": c, "kind": "predicate", "label": l} for c, l in preds.items()])

    facts: list[dict] = []
    next_id = [1000]
    rel_id = [1]

    def ent() -> int:
        next_id[0] += rng.randint(1, 9)
        return next_id[0]

    def fact(s: int, p: str, o: str, *, obj_ent: int | None = None, rid: int = 0, rpred: str | None = None,
             conf: float = 1.0, key: str | None = None) -> None:
        facts.append({"snapshot": USER_SNAP, "source_table": "stable_graph", "subject": s, "predicate": p,
                      "predicate_label": preds.get(p), "object": o, "object_entity": obj_ent,
                      "relationship_id": rid, "relationship_predicate": rpred or "", "confidence": conf,
                      "source_mask": rng.choice([1, 2, 4, 6]), "source_key": key, "ts": _ts(rng.uniform(0, 300))})

    def edge(s: int, p: str, target: int | None, qualifiers: dict[str, str]) -> None:
        rid = rel_id[0]
        rel_id[0] += 1
        conf = round(rng.uniform(0.5, 1.0), 2)
        for q, v in qualifiers.items():
            fact(s, p, v, obj_ent=target if v.startswith("md:") else None, rid=rid, rpred=q, conf=conf)

    orgs = []
    for name in ORGS:
        e = ent()
        orgs.append(e)
        fact(e, "PS1", "SB10")
        fact(e, "PS33", name)
    software = []
    for bid, name in APPS:
        e = ent()
        software.append(e)
        fact(e, "PS1", "SB144")
        fact(e, "PS33", name)
        fact(e, "PS72", bid)
    me = ent()
    fact(me, "PS1", "SB104")
    fact(me, "PS33", "Mock User")
    fact(me, "nm_isCurrentUser", "1")
    people = []
    for i in range(60):
        e = ent()
        people.append(e)
        fact(e, "PS1", "SB104")
        if i < 40:  # the rest are unnamed, as many graph persons are
            fact(e, "PS33", _person_name(rng))
        fact(e, "PS72", f"phPerson:{_u(rng)}", key=f"phPerson:{_u(rng)}/L0/070")
    for e in people[:30]:
        edge(me, "PS598", e, {"PS1": "CS165", "PS45": f"md:{e}", "relationship": rng.choice(RELATIONS),
                              "nm_confidence": str(round(rng.uniform(0.5, 1), 2))})
        edge(e, "PS520", None, {"PS1": "CS165", "PS407": f"+1 555 01{rng.randint(10, 99)}"})
    for e in people[:25]:
        o = rng.choice(orgs)
        edge(e, "PS45", o, {"PS1": "SB10", "PS45": f"md:{o}"})
    for e in software:
        o = rng.choice(orgs)
        edge(e, "PS194", o, {"PS1": "SB10", "PS194": f"md:{o}"})
    put("kg_fact", facts)

    # ---------------------------------------------------------- Biome streams
    recs: list[dict] = []
    off = 0
    t = _ts(days)
    while t < NOW:
        hour = t.hour
        awake = 8 <= hour <= 23
        t += timedelta(minutes=rng.expovariate(1 / (6 if awake else 90)))
        bid, name = rng.choices(APPS, APP_WEIGHTS)[0]
        for starting in (1, 0):
            off += 1
            recs.append({"snapshot": USER_SNAP, "grp": "biome", "stream": "App.InFocus", "visibility": "restricted",
                         "origin": "local", "device": "", "file": "streams/restricted/App.InFocus/local/1",
                         "offset": off, "segb_version": 2, "state": "Written",
                         "ts": t if starting else t + timedelta(minutes=rng.uniform(0.5, 30)),
                         "crc_ok": True,
                         "decoded": json.dumps({"2": 1, "3": starting, "4": t.timestamp() - 978307200,
                                                "6": bid, "9": f"{rng.randint(1, 20)}.{rng.randint(0, 9)}",
                                                "11": 1, "12": 1, "13": 0})})
    for i in range(400):  # tombstones
        off += 1
        recs.append({"snapshot": USER_SNAP, "grp": "biome", "stream": "App.InFocus", "visibility": "restricted",
                     "origin": "local/tombstone", "device": "", "file": "streams/restricted/App.InFocus/local/tombstone/1",
                     "offset": off, "segb_version": 2, "state": "Deleted", "ts": _ts(rng.uniform(days, days + 30)),
                     "crc_ok": False})
    tracks = [("Placeholder Song", "The Mockups"), ("Fixture Blues", "Seed 7"), ("Synthetic Sunrise", "Lorem Ipsum"),
              ("Null Pointer Waltz", "The Exceptions")]
    for i in range(600):
        t = _ts(rng.uniform(0, days))
        title, artist = rng.choice(tracks)
        recs.append({"snapshot": USER_SNAP, "grp": "biome", "stream": "Media.NowPlaying", "visibility": "restricted",
                     "origin": rng.choice(["local", "remote"]), "device": "MOCK-PHONE-1", "file": "streams/restricted/Media.NowPlaying/local/1",
                     "offset": i, "segb_version": 2, "state": "Written", "ts": t, "crc_ok": True,
                     "decoded": json.dumps({"1": rng.choice(["com.apple.Music", "com.spotify.client"]),
                                            "3": title, "4": artist, "8": rng.randint(120, 360)})})
    for i in range(300):
        t = _ts(rng.uniform(0, days))
        recs.append({"snapshot": SYS_SNAP, "grp": "biome_system", "stream": "Device.Wireless.Bluetooth",
                     "visibility": "", "origin": "local", "device": "",
                     "file": "streams/Device.Wireless.Bluetooth/local/1", "offset": i, "segb_version": 2,
                     "state": "Written", "ts": t, "crc_ok": True,
                     "decoded": json.dumps({"1": rng.choice(["Mock Headphones", "Fake Keyboard", "Sample Speaker"]),
                                            "2": rng.choice([0, 1])})})
    put("biome_record", recs)

    # ---------------------------------------------------------- Biome Sets
    items: list[dict] = []

    def item(set_name: str, source: str | None, content: dict, meta: dict, fields: dict | None = None,
             deleted: bool = False) -> None:
        w = _ts(rng.uniform(0, 120))
        items.append({"snapshot": USER_SNAP, "grp": "biome",
                      "set_key": set_name + (f"@{source}" if source else ""), "set_name": set_name,
                      "associated_set": None, "source_identifier": source,
                      "file": f"sets/Default/{set_name}/Database/Set.db",
                      "instance_hash": rng.getrandbits(62), "source_item_id_hash": rng.getrandbits(62),
                      "content_hash": rng.getrandbits(62), "device_row_id": 1, "sequence_number": len(items),
                      "written_at": w, "deleted_at": min(w + timedelta(days=rng.uniform(1, 20)), NOW) if deleted else None,
                      "container": "v1+lzfse",
                      "content_decoded": json.dumps({"$bytes": 200, "container": "v1+lzfse", "format": "protobuf",
                                                     "value": content}),
                      "metacontent_decoded": json.dumps({"$bytes": 40, "container": "", "format": "protobuf",
                                                         "value": meta}),
                      "fields": json.dumps(fields or {})})

    for bid, name in APPS:
        item("App.InstalledApp", None, {"1": bid, "3": name}, {"1": bid, "2": f"{rng.randint(1, 30)}.{rng.randint(0, 9)}"})
    entity_types = {"com.apple.mail": ["MailMessageEntity"], "com.apple.Safari": ["BookmarkEntity", "TabEntity"],
                    "com.apple.Notes": ["NoteEntity", "FolderEntity"], "com.apple.reminders": ["ReminderEntity"],
                    "com.apple.Photos": ["AssetEntity", "AlbumEntity"]}
    titles = ["Quarterly plan", "Grocery list", "Trip ideas", "Meeting notes", "Recipe: soup", "Book list",
              "Gift ideas", "Bike repair", "Garden layout", "Weekend hike"]
    for app, types in entity_types.items():
        for i in range(rng.randint(40, 120)):
            ty = rng.choice(types)
            eid = _u(rng)
            item("App.Intents.IndexedEntity", app,
                 {"1": ty, "5": {"1": "title", "2": rng.choice(titles)}, "6": {"1": rng.choice(titles)}},
                 {"1": eid, "4": ty, "6": eid}, {"FB9FC": ty, "FB9FE": eid}, deleted=rng.random() < 0.1)
    for i in range(6):
        item("TextUnderstanding.Extracted.Flight", "com.apple.mail",
             {"1": rng.choice(["Dummy Airlines", "Mock Air"]), "2": f"DA{rng.randint(100, 999)}",
              "3": rng.choice(["SEA", "PDX", "SFO", "JFK"]), "4": rng.choice(["LAX", "ORD", "BOS"])},
             {"1": _u(rng)})
    put("biome_set_item", items)
    put("biome_set_state", [{"snapshot": USER_SNAP, "grp": "biome", "set_key": k, "file": "Set.db",
                             "key": "lastDeltaDate", "value": str(NOW.timestamp())}
                            for k in sorted({i["set_key"] for i in items})])

    # ---------------------------------------------------------- interactionC (system snapshot)
    contacts = []
    for pk in range(1, 41):
        nm = _person_name(rng)
        contacts.append({"snapshot": SYS_SNAP, "grp": "coreduet_system", "file": "interactionC.db", "pk": pk,
                         "identifier": f"mock{pk}@example.com" if pk % 3 else f"+1555010{pk:02d}",
                         "display_name": nm, "person_id": _u(rng), "type": 1, "display_type": 1,
                         "incoming_sender_count": rng.randint(0, 300), "incoming_recipient_count": rng.randint(0, 50),
                         "outgoing_recipient_count": rng.randint(0, 300), "created_at": _ts(rng.uniform(100, 900))})
    put("interaction_contact", contacts)
    inter = []
    weights = [c["incoming_sender_count"] + c["outgoing_recipient_count"] + 1 for c in contacts]
    for pk in range(1, 1501):
        t = _ts(rng.uniform(0, days))
        out = rng.random() < 0.45
        to = rng.choices(contacts, weights, k=rng.choice([1, 1, 1, 2, 3]))
        inter.append({"snapshot": SYS_SNAP, "grp": "coreduet_system", "file": "interactionC.db", "pk": pk,
                      "uuid": _u(rng), "bundle_id": rng.choice(["com.apple.MobileSMS", "com.apple.mail",
                                                                  "com.tinyspeck.slackmacgap"]),
                      "direction": int(out), "direction_label": "outgoing" if out else "incoming",
                      "mechanism": rng.choice([0, 4, 13]), "is_response": rng.random() < 0.3,
                      "start_at": t, "end_at": t, "created_at": t,
                      "group_name": rng.choice([None, None, "Family", "Book club"]),
                      "sender_pk": None if out else to[0]["pk"], "recipient_count": len(to),
                      "recipient_pks": [c["pk"] for c in to] if out else [0], "keywords": []})
    put("interaction", inter)

    # ---------------------------------------------------------- knowledgeC
    kc = []
    for pk in range(1, 2001):
        t = _ts(rng.uniform(0, days))
        stream = rng.choices(["/app/usage", "/display/isBacklit", "/device/isPluggedIn", "/app/webUsage"],
                             [6, 2, 1, 1])[0]
        bid = rng.choices(APPS, APP_WEIGHTS)[0][0]
        kc.append({"snapshot": USER_SNAP, "grp": "knowledge", "file": "knowledgeC.db", "pk": pk, "stream": stream,
                   "start_at": t, "end_at": t + timedelta(minutes=rng.uniform(0.2, 45)), "created_at": t,
                   "seconds_from_gmt": -28800,
                   "value_string": bid if stream.startswith("/app") else None,
                   "value_integer": None if stream.startswith("/app") else rng.choice([0, 1]),
                   "value_type": 0, "confidence": 1.0, "uuid": _u(rng), "bundle_id": bid,
                   "source": json.dumps({"bundleid": bid}), "metadata": json.dumps({})})
    put("kc_event", kc)

    # ---------------------------------------------------------- Photos
    persons, faces, assets, moments = [], [], [], []
    for pk in range(1, 81):
        named = pk <= 25
        nm = _person_name(rng) if named else ""
        persons.append({"snapshot": USER_SNAP, "pk": pk, "uuid": _u(rng), "display_name": nm.split(" ")[0],
                        "full_name": nm, "face_count": 0, "type": 0, "verified_type": 1 if named else 0,
                        "merge_target_pk": None, "md_id": str(people[pk - 1]) if pk <= len(people) else None,
                        "is_me_confidence": 0.0})
    places = ["Fictional Park", "Sample Beach", "Mock Mountain", "Placeholder Plaza", "Test Town"]
    asset_pk = 0
    for mpk in range(1, 61):
        start = _ts(rng.uniform(0, 365))
        n = rng.randint(3, 40)
        lat, lon = HOME[0] + rng.uniform(-0.5, 0.5), HOME[1] + rng.uniform(-0.5, 0.5)
        moments.append({"snapshot": USER_SNAP, "pk": mpk, "uuid": _u(rng), "start_at": start,
                        "end_at": start + timedelta(hours=rng.uniform(0.5, 8)), "title": rng.choice(places),
                        "subtitle": "", "latitude": lat, "longitude": lon, "asset_count": n})
        for _ in range(n):
            asset_pk += 1
            assets.append({"snapshot": USER_SNAP, "pk": asset_pk, "uuid": _u(rng),
                           "created_at": start + timedelta(minutes=rng.uniform(0, 300)), "added_at": start,
                           "latitude": lat + rng.uniform(-0.01, 0.01), "longitude": lon + rng.uniform(-0.01, 0.01),
                           "kind": int(rng.random() < 0.1), "favorite": rng.random() < 0.05, "hidden": False,
                           "trashed": False, "moment_pk": mpk, "filename": f"IMG_{asset_pk:04d}.HEIC"})
            for _ in range(rng.choice([0, 0, 1, 1, 2])):
                p = rng.choice(persons)
                p["face_count"] += 1
                faces.append({"snapshot": USER_SNAP, "pk": len(faces) + 1, "uuid": _u(rng), "person_pk": p["pk"],
                              "asset_pk": asset_pk, "quality": round(rng.random(), 2), "manual": False, "hidden": False})
    put("photo_person", persons)
    put("photo_face", faces)
    put("photo_asset", assets)
    put("photo_moment", moments)

    # ---------------------------------------------------------- Contacts
    cards = []
    groups_pool = ["Family", "Friends", "Work", "Book club"]
    for pk in range(1, 71):
        is_org = pk > 60
        first, last = rng.choice(FIRST), rng.choice(LAST)
        org = rng.choice(ORGS) if (is_org or rng.random() < 0.5) else None
        emails = [{"label": rng.choice(["home", "work"]), "value": f"{first.lower()}.{last.lower()}{pk}@example.com"}]
        phones = [{"label": rng.choice(["mobile", "home", "work"]), "value": f"+1 555 01{pk:02d}"}
                  for _ in range(rng.choice([0, 1, 1, 2]))]
        addresses = ([{"label": "home", "street": f"{rng.randint(1, 999)} Example St", "city": "Test Town",
                       "state": "WA", "zip": "00000", "country": "United States"}] if rng.random() < 0.3 else [])
        related = ([{"label": rng.choice(RELATIONS), "value": _person_name(rng)}] if rng.random() < 0.2 else [])
        name = org if is_org else f"{first} {last}"
        cards.append({"snapshot": USER_SNAP, "grp": "contacts",
                      "source": "contacts/Sources/MOCK-SOURCE/AddressBook-v22.abcddb", "pk": pk,
                      "uid": f"{_u(rng)}:ABPerson", "kind": "organization" if is_org else "person",
                      "display_name": name, "first_name": None if is_org else first, "last_name": None if is_org else last,
                      "organization": org, "job_title": rng.choice([None, "Engineer", "Designer", "Baker", "Pilot"]),
                      "birthday": (_ts(rng.uniform(7000, 25000)) if not is_org and rng.random() < 0.4 else None),
                      "created_at": _ts(rng.uniform(200, 3000)), "modified_at": _ts(rng.uniform(0, 200)),
                      "is_me": pk == 1, "emails": [e["value"] for e in emails], "phones": [p["value"] for p in phones],
                      "groups": rng.sample(groups_pool, rng.choice([0, 0, 1, 1, 2])),
                      "details": json.dumps({"emails": emails, "phones": phones, "addresses": addresses,
                                             "urls": [], "related": related, "social": []})})
    cards[0].update(display_name="Mock User", first_name="Mock", last_name="User", emails=["mock.user@example.com"],
                    details=json.dumps({"emails": [{"label": "home", "value": "mock.user@example.com"}],
                                        "phones": [], "addresses": [], "urls": [], "related": [], "social": []}))
    put("contact", cards)

    # ---------------------------------------------------------- Calendar
    events, occ = [], []
    cal_names = [("iCloud", "Home"), ("iCloud", "Family"), ("Exchange", "Work"), ("Subscribed", "Holidays")]
    titles = {"Home": ["Dentist", "Gym", "Plumber visit", "Dinner with friends", "Haircut"],
              "Family": ["Birthday party", "School play", "Family dinner"],
              "Work": ["Design review", "1:1", "Planning", "Customer call", "Offsite"],
              "Holidays": ["Fictional Day", "Placeholder Holiday"]}
    people_pool = [c for c in cards if c["kind"] == "person"]
    for pk in range(1, 181):
        store_name, cal = rng.choice(cal_names)
        start = _ts(rng.uniform(-14, 60)).replace(minute=0, second=0, microsecond=0)
        all_day = cal == "Holidays"
        dur = timedelta(days=1) if all_day else timedelta(minutes=rng.choice([30, 60, 90, 120]))
        attendees = [{"name": c["display_name"], "email": c["emails"][0], "phone": None,
                      "status": rng.choice([0, 1, 2]), "role": 1, "is_self": False}
                     for c in rng.sample(people_pool, rng.choice([0, 0, 1, 2, 4]))]
        if attendees:
            attendees.append({"name": "Mock User", "email": cards[0]["emails"][0], "phone": None, "status": 2,
                              "role": 1, "is_self": True})
        loc = rng.choice([None, None, "Fictional Park", "Sample Cafe", "Office"])
        events.append({"snapshot": USER_SNAP, "grp": "calendar", "pk": pk, "uuid": _u(rng), "kind": "event",
                       "entity_type": 2, "summary": rng.choice(titles[cal]), "description": None,
                       "start_at": start, "end_at": start + dur, "start_tz": "America/Los_Angeles",
                       "all_day": all_day, "calendar": cal, "store": store_name, "location": loc,
                       "latitude": HOME[0] + rng.uniform(-0.1, 0.1) if loc else None,
                       "longitude": HOME[1] + rng.uniform(-0.1, 0.1) if loc else None,
                       "status": 1, "availability": 0, "has_recurrences": False,
                       "organizer": attendees[0]["name"] if attendees else None,
                       "conference_url": "https://meet.example.com/mock" if cal == "Work" and rng.random() < 0.5 else None,
                       "created_at": start - timedelta(days=rng.uniform(1, 30)), "modified_at": start - timedelta(days=1),
                       "attendee_count": len(attendees), "attendees": json.dumps(attendees)})
    for pk, (summary, weekday_hour) in enumerate([("Team standup", 9), ("Weekly review", 15), ("Swim lesson", 17)],
                                                  start=1000):
        first_start = (NOW - timedelta(days=28)).replace(hour=weekday_hour, minute=0, second=0, microsecond=0)
        events.append({"snapshot": USER_SNAP, "grp": "calendar", "pk": pk, "uuid": _u(rng), "kind": "event",
                       "entity_type": 2, "summary": summary, "start_at": first_start,
                       "end_at": first_start + timedelta(minutes=30), "all_day": False,
                       "calendar": "Work" if pk < 1002 else "Family", "store": "iCloud", "status": 1,
                       "has_recurrences": True, "attendee_count": 0, "attendees": "[]",
                       "created_at": first_start - timedelta(days=90)})
        for week in range(10):
            s = first_start + timedelta(weeks=week)
            occ.append({"snapshot": USER_SNAP, "event_pk": pk, "start_at": s, "end_at": s + timedelta(minutes=30)})
    for pk in range(2000, 2015):
        due = _ts(rng.uniform(-10, 20))
        events.append({"snapshot": USER_SNAP, "grp": "calendar", "pk": pk, "uuid": _u(rng), "kind": "reminder",
                       "entity_type": 3, "summary": rng.choice(["Buy milk", "Call plumber", "Renew mock licence"]),
                       "calendar": "Reminders", "store": "iCloud", "has_recurrences": False, "due_at": due,
                       "completed_at": due if rng.random() < 0.5 else None, "attendee_count": 0, "attendees": "[]"})
    put("calendar_event", events)
    put("calendar_occurrence", occ)

    # ---------------------------------------------------------- a mirrored database
    con.execute("CREATE SCHEMA IF NOT EXISTS ip_artifacts_entitytagging_entitytagging")
    con.execute("""CREATE OR REPLACE TABLE ip_artifacts_entitytagging_entitytagging.tags
                   (snapshot VARCHAR, entityId BIGINT, tag VARCHAR, score DOUBLE)""")
    tags = [(USER_SNAP, e, rng.choice(RELATIONS), round(rng.random(), 3)) for e in people[:30]]
    con.executemany("INSERT INTO ip_artifacts_entitytagging_entitytagging.tags VALUES (?,?,?,?)", tags)
    put("mirror_table", [{"snapshot": USER_SNAP, "grp": "intelligence_platform",
                          "relpath": "Artifacts/entityTagging/entityTagging.db",
                          "schema_name": "ip_artifacts_entitytagging_entitytagging", "table_name": "tags",
                          "rows": len(tags), "skipped": None}])
    counts["ip_artifacts_entitytagging_entitytagging.tags"] = len(tags)

    # ---------------------------------------------------------- search documents and index
    from . import search, table_docs

    counts["search_doc"] = sum(search.build_docs(con, s) for s in (USER_SNAP, SYS_SNAP))
    search.build_index(con)
    table_docs.apply(con)
    con.execute("CHECKPOINT")
    con.close()
    return counts
