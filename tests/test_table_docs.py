"""Every table is described, and docs/DATA_PRIVACY.md carries the same text."""

import re
from pathlib import Path

from applekg import store, table_docs

DOC = Path(__file__).parent.parent / "docs/DATA_PRIVACY.md"


def test_every_typed_relation_is_described():
    names = re.findall(r"CREATE (?:TABLE IF NOT EXISTS|OR REPLACE VIEW) (\w+)", store.schema_sql())
    assert set(names) | {"applekg_meta"} == set(table_docs.TABLES)


def test_document_matches_comments():
    text = DOC.read_text()
    docs = [*table_docs.TABLES.values(), *table_docs.SCHEMAS.values(), *(d for _, _, d in table_docs.MIRROR_TABLES)]
    for d in docs:
        assert d.level in table_docs.LEVELS
        assert f"| {d.contents} | {d.level} | {d.privacy} |" in text, d.contents


def test_comments_are_written_on_create(tmp_path):
    con = store.connect(tmp_path / "x.duckdb")
    rows = con.execute("SELECT table_name, comment FROM duckdb_tables() UNION ALL "
                       "SELECT view_name, comment FROM duckdb_views() WHERE NOT internal").fetchall()
    con.close()
    assert dict(rows) == {n: d.comment() for n, d in table_docs.TABLES.items()}


def test_comment_updates_existing_store(tmp_path):
    db = tmp_path / "x.duckdb"
    con = store.connect(db)
    con.execute("INSERT INTO kg_label VALUES ('s', 'c', 'class', 'l')")
    con.execute("CREATE SCHEMA contacts_x")
    con.execute('CREATE TABLE contacts_x."ZABCDNOTE" (snapshot VARCHAR)')
    con.close()
    assert store.comment(db) == len(table_docs.TABLES) + 1
    con = store.connect(db, read_only=True)
    note = con.execute("SELECT comment FROM duckdb_tables() WHERE table_name = 'ZABCDNOTE'").fetchone()[0]
    assert note.startswith("contacts_x.ZABCDNOTE: Free-text notes")
    assert con.execute("SELECT count(*) FROM kg_label").fetchone()[0] == 1
    con.close()
