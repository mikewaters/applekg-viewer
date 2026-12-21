"""Viewer tables page through whole queries on the server, so no row is out of reach."""

import pytest

from applekg import AppleData, mock
from applekg.api import Query


def test_paging_reaches_every_row(tmp_path):
    db = tmp_path / "mock.duckdb"
    mock.build(db)
    with AppleData(db) as d:
        top = d.streams()[0]
        q = d.stream_records_query(top["stream"], state=None)
        total = d.count(q)
        assert total == top["records"] and total > 200
        seen = []
        for off in range(0, total, 500):
            seen += d.page(q, off, 500)
        assert len(seen) == total
        newest = [r["ts"] for r in d.page(q, 0, 5)]
        assert newest == sorted(newest, reverse=True)  # the query's own order
        assert d.page(q, 0, 1, sort="ts")[0]["ts"] == min(r["ts"] for r in seen)
        assert d.page(q, 0, 1, sort="ts", descending=True)[0]["ts"] == max(r["ts"] for r in seen)
        with pytest.raises(ValueError):
            d.page(q, 0, 5, sort="ts; DROP TABLE x")
        # the list helpers keep their limits
        assert len(d.stream_records(top["stream"], state=None, limit=7)) == 7
        # free SQL, as the SQL tab runs it
        assert d.count(Query("SELECT * FROM kg_entity")) == d.overview()["kg_entity"]
        for name in ("entities_query", "moments_query", "photo_people_query", "address_book_query"):
            assert d.count(getattr(d, name)()) > 0
        assert d.count(d.calendar_entries_query("2098-01-01", "2099-06-01")) > 0
        assert d.count(d.timeline_query("2098-01-01", "2099-06-01")) > 1000
