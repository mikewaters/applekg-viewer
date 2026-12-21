"""Contacts and Calendar readers, on synthetic fixtures (tests/fixtures_readers.py)."""

from applekg import AppleData, snapshot, store
from applekg.calendars import CalendarStore
from applekg.contacts import AddressBook, label


def test_contacts_reader(snapshot_dir):
    assert label("_$!<Mobile>!$_") == "Mobile" and label("custom") == "custom"
    with AddressBook(snapshot_dir / "contacts/Sources/SRC-1/AddressBook-v22.abcddb") as ab:
        cs = {c.uid: c for c in ab.contacts()}
    assert set(cs) == {"C-1:ABPerson", "C-2:ABPerson"}  # the group is not a contact
    sam = cs["C-1:ABPerson"]
    assert sam.display_name == "Sam Sample" and sam.kind == "person" and sam.is_me
    assert [p["value"] for p in sam.phones] == ["+1 555 0101", "+1 555 0102"]  # by ordering index
    assert sam.phones[0]["label"] == "Mobile" and sam.emails[0]["value"] == "sam@example.com"
    assert sam.related == [{"label": "Sister", "value": "Pat Sample"}]
    assert sam.groups == ["Friends"] and sam.birthday.year == 2010
    bakery = cs["C-2:ABPerson"]
    assert bakery.kind == "organization" and bakery.display_name == "Fictional Bakery"
    assert bakery.addresses[0]["city"] == "Test Town"


def test_calendar_reader(snapshot_dir):
    with CalendarStore(snapshot_dir / "calendar/Calendar.sqlitedb") as cs:
        ev = {e.uuid: e for e in cs.events()}
        occ = list(cs.occurrences())
    picnic = ev["E-1"]
    assert picnic.kind == "event" and picnic.calendar == "Home" and picnic.store == "iCloud"
    assert picnic.location == "Fictional Park" and picnic.latitude == 47.6
    assert picnic.organizer == "Sam Sample"
    assert {a["email"] for a in picnic.attendees} == {"sam@example.com", "me@example.com"}
    assert any(a["is_self"] for a in picnic.attendees)
    assert (picnic.end - picnic.start).total_seconds() == 7200
    assert ev["E-2"].has_recurrences and ev["E-2"].conference_url
    assert ev["R-1"].kind == "reminder" and ev["R-1"].completed is not None
    assert len(occ) == 3


def test_contacts_calendar_ingest(snapshot_dir, tmp_path):
    db = tmp_path / "kg.duckdb"
    counts = store.ingest(snapshot.Snapshot(snapshot_dir), db, steps=["contacts", "calendar"])
    assert counts == {"contacts": 2, "calendar": 6}
    with AppleData(db) as d:
        entries = d.sql("SELECT summary, repeats FROM calendar_entry ORDER BY start_at")
        # the one-off picnic once, the weekly standup at both cached occurrences
        assert [(e["summary"], e["repeats"]) for e in entries] == [
            ("Standup", True), ("Standup", True), ("Picnic", False)]
        c = d.sql("SELECT * FROM contact WHERE uid = 'C-1:ABPerson'")[0]
        assert c["phones"] == ["+1 555 0101", "+1 555 0102"] and c["groups"] == ["Friends"]
        people = d.sql("SELECT * FROM person_mention WHERE source = 'contacts'")
        assert [p["display_name"] for p in people] == ["Sam Sample"]  # organisations are not people
