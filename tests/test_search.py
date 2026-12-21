"""Cross-source full-text search (applekg.search), on the mock store and the synthetic snapshot."""

from applekg import AppleData, mock, snapshot, store


def test_search_on_mock(tmp_path):
    db = tmp_path / "mock.duckdb"
    mock.build(db)
    with AppleData(db) as d:
        assert d.has_search_index
        sources = {s["source"] for s in d.search_sources()}
        assert sources >= {"biome", "biome_set", "graph", "contact", "calendar", "interaction", "photo_moment"}
        # stemmed: 'parties' finds the 'Birthday party' events
        hits = d.search("parties", source="calendar", limit=20)
        assert hits and all("party" in h["title"].lower() for h in hits)
        assert hits == sorted(hits, key=lambda h: -h["score"])
        # one query reaches several sources
        mail = d.search("com.apple.mail", limit=500)
        assert {"biome", "knowledgeC"} <= {h["source"] for h in mail} or len({h["source"] for h in mail}) > 1
        # every hit opens its item
        for h in d.search("Mock User", limit=20):
            assert d.search_item(h["source"], h["ref"], h["snapshot"]) is not None
        # pageable like every other viewer query
        q = d.search_query("apple")
        assert d.count(q) > 20 and len(d.page(q, 20, 10)) == 10
        assert d.search("zzzznotaword") == []


def test_field_filters(tmp_path):
    from applekg import search

    assert search.parse('ghostty bundle_id:mitchellh v>1.3 summary:"a b"') == (
        "ghostty", [("bundle_id", ":", "mitchellh"), ("v", ">", "1.3"), ("summary", ":", "a b")])
    db = tmp_path / "mock.duckdb"
    mock.build(db)
    with AppleData(db) as d:
        assert {"bundle_id", "short_version", "stream", "state"} <= set(d.search_fields("biome"))
        # structured only: newest first
        hits = d.search("bundle_id=com.apple.mail stream:App.InFocus", limit=30)
        assert hits and all(h["fields"] and '"com.apple.mail"' in h["fields"] for h in hits)
        assert [h["ts"] for h in hits] == sorted((h["ts"] for h in hits), reverse=True)
        # contains + wildcard, raw field numbers too
        assert len(d.search("bundle_id:*Safari", source="biome", limit=5)) == 5
        assert len(d.search("6:Safari", source="biome", limit=5)) == 5
        # numbers and times
        big = d.search("face_count>=10", source="photo_person", limit=500)
        assert big and all(__import__("json").loads(h["fields"])["face_count"] >= 10 for h in big)
        recent = d.search("ts>2098-12-25 source:calendar", limit=500)
        assert recent and min(h["ts"].date() for h in recent) >= __import__("datetime").date(2098, 12, 24)
        # words and fields together
        assert all(h["source"] == "calendar" for h in d.search("party kind:event", limit=20))
        import pytest
        with pytest.raises(ValueError):
            d.search_query("ts>yesterday")


def test_search_without_index_falls_back(tmp_path):
    db = tmp_path / "mock.duckdb"
    mock.build(db)
    with AppleData(db) as d:
        d._fts = False  # as if the fts extension were not available
        hits = d.search("Birthday party", source="calendar", limit=5)
        assert hits and all(h["score"] is None for h in hits)


def test_search_step_in_ingest(snapshot_dir, tmp_path):
    db = tmp_path / "kg.duckdb"
    counts = store.ingest(snapshot.Snapshot(snapshot_dir), db)
    assert counts["search"] > 0
    with AppleData(db) as d:
        assert {h["source"] for h in d.search("Sam", limit=50)} >= {"contact", "calendar"}
        assert d.search("Picnic")[0]["title"] == "Picnic"
