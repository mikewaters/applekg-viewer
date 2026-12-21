"""The mock store fills every view, and the viewer's queries run on it."""

from applekg import AppleData, mock


def test_mock_store_and_summaries(tmp_path):
    db = tmp_path / "mock.duckdb"
    counts = mock.build(db)
    assert counts["kg_fact"] > 100 and counts["biome_record"] > 1000 and counts["interaction"] == 1500
    # deterministic
    assert mock.build(tmp_path / "again.duckdb") == counts

    with AppleData(db) as d:
        assert d.is_mock
        o = d.overview()
        assert all(o[k] > 0 for k in ("kg_entity", "kg_edge", "biome_record", "biome_set_item", "interaction",
                                      "kc_event", "photo_asset", "photo_moment", "mirrored_tables"))
        assert {c["class_label"] for c in d.classes()} == {"person", "software", "organization"}
        me = d.entities(search="Mock User")[0]
        assert me["is_current_user"]
        ent = d.entity(me["entity"])
        assert len(ent["edges"]) == 30 and all(e["target_entity"] for e in ent["edges"])
        assert d.streams()[0]["stream"] == "App.InFocus"
        assert d.stream_records("Media.NowPlaying", limit=5)
        assert {s["set_name"] for s in d.sets()} >= {"App.InstalledApp", "App.Intents.IndexedEntity"}
        a, b = d.time_range()
        assert a < b
        assert d.top_apps(str(a), str(b))[0]["switches"] > 0
        days = d.activity_by_day(str(a), str(b))
        assert len(days) >= 20 and sum(r["app_switches"] for r in days) > 0
        assert d.timeline(str(a), str(b), limit=50)
        assert d.contacts()[0]["display_name"]
        assert d.moments()
        assert len(d.sql("SELECT * FROM biome_record", limit=7)) == 7
        assert d.sql("SELECT count(*) n FROM ip_artifacts_entitytagging_entitytagging.tags")[0]["n"] == 30
        # deletions never lie in the future
        assert d.sql(f"SELECT count(*) n FROM biome_set_item WHERE deleted_at > TIMESTAMPTZ '{mock.NOW}'")[0]["n"] == 0

        # contacts and calendar
        assert o["contact"] == 70 and o["calendar_event"] > 150
        me_card = d.address_book("Mock User")[0]
        assert me_card["is_me"] and d.contact(me_card["uid"])["details"]
        assert "contacts" in {p["source"] for p in d.people()}
        entries = d.calendar_entries("2098-12-01", "2099-03-01")
        assert any(e["repeats"] for e in entries) and any(not e["repeats"] for e in entries)
        ev = d.calendar_event(entries[0]["event_pk"], entries[0]["snapshot"])
        assert ev["summary"] == entries[0]["summary"]
        assert {c["calendar"] for c in d.calendars()} >= {"Home", "Work", "Reminders"}
        assert "calendar" in {t["kind"] for t in d.timeline("2098-12-01", "2099-03-01", limit=5000)}
        assert sum(r["events"] for r in d.activity_by_day(str(a), str(b))) > 0

        d.snapshot = mock.SYS_SNAP
        assert d.overview()["kg_entity"] == 0 and d.overview()["interaction"] == 1500


def test_viewer_helpers():
    from datetime import datetime

    from applekg import viewer

    assert viewer.cell(None) == "" and viewer.cell(b"abc") == "<3 bytes>"
    assert viewer.cell(datetime(2020, 1, 2, 3, 4)) == "2020-01-02 03:04"
    assert viewer.cell("x" * 500).endswith("…") and len(viewer.cell("x" * 500)) == viewer.MAX_CELL + 1
    assert viewer.pretty('{"a": 1}') == '{\n  "a": 1\n}'
