"""Reader for the IntelligencePlatform personal knowledge graph (graph.db).

graph.db is a reified triple store. Each row of stable_graph / event_graph is
(subject, predicate, object) plus relationshipId / relationshipPredicate (which
group rows into one reified edge carrying its own confidence), confidence,
sources and timestamp (Cocoa seconds). expired_* tables keep withdrawn facts.
Predicate and class codes (PS33, SB104, CS165, nm_*) are labelled by
ontology.db (tables `class` and `predicate`).

Column sets drift between macOS releases, so every query here selects only
columns that exist.
"""

from __future__ import annotations

import re
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path

from .snapshot import open_readonly

COCOA_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
FACT_TABLES = ("stable_graph", "event_graph", "expired_stable_graph", "expired_event_graph")

# Well-known codes (from ontology.db labels and public write-ups).
P_TYPE = "PS1"  # rdf:type-like: what kind of thing this is
P_NAME = "PS33"
P_MEMBER_OF = "PS45"
P_EMPLOYER = "PS500"
P_ASSOCIATED_WITH = "PS598"
C_PERSON = "SB104"
P_IS_CURRENT_USER = "nm_isCurrentUser"

_REF = re.compile(r"^md:(-?\d+)$")  # entity references look like md:<int64>


def cocoa_to_datetime(value: float | int | None) -> datetime | None:
    if value is None:
        return None
    try:
        return COCOA_EPOCH + timedelta(seconds=float(value))
    except (TypeError, ValueError, OverflowError):
        return None


def entity_ref(obj: object) -> int | None:
    """If a fact's object points at another entity, return that entity id."""
    if isinstance(obj, int):
        return None  # plain integer literal; ambiguous, treat as value
    if isinstance(obj, str):
        m = _REF.match(obj)
        if m:
            return int(m.group(1))
    return None


@dataclass(frozen=True)
class Fact:
    table: str
    subject: int | str
    predicate: str
    object: object
    relationship_id: object = None
    relationship_predicate: str | None = None
    confidence: float | None = None
    timestamp: datetime | None = None
    sources: object = None  # bitmask of source pipelines
    source_key: str | None = None  # sourceDuplicates: originating record key(s)

    @property
    def is_simple(self) -> bool:
        """A plain (subject, predicate, object) fact, not a qualifier row of a reified edge."""
        return not self.relationship_id


class KnowledgeGraph:
    def __init__(self, graph_db: Path, ontology_db: Path | None = None):
        self.graph_db = Path(graph_db)
        self.ontology_db = Path(ontology_db) if ontology_db else None
        self.con: sqlite3.Connection = open_readonly(self.graph_db)
        self._columns: dict[str, list[str]] = {}
        self.predicate_labels: dict[str, str] = {}
        self.class_labels: dict[str, str] = {}
        if self.ontology_db and self.ontology_db.exists():
            self._load_ontology()

    def close(self) -> None:
        self.con.close()

    def __enter__(self) -> KnowledgeGraph:
        return self

    def __exit__(self, *exc) -> None:
        self.close()

    # -- schema -----------------------------------------------------------
    def tables(self) -> list[str]:
        return [r[0] for r in self.con.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]

    def columns(self, table: str) -> list[str]:
        if table not in self._columns:
            self._columns[table] = [r[1] for r in self.con.execute(f'PRAGMA table_info("{table}")')]
        return self._columns[table]

    def fact_tables(self) -> list[str]:
        have = set(self.tables())
        return [t for t in FACT_TABLES if t in have]

    def _load_ontology(self) -> None:
        ont = open_readonly(self.ontology_db)
        try:
            have = {r[0] for r in ont.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            for table, target in (("predicate", self.predicate_labels), ("class", self.class_labels)):
                if table not in have:
                    continue
                cols = {r[1] for r in ont.execute(f'PRAGMA table_info("{table}")')}
                if {"id", "label"} <= cols:
                    for row in ont.execute(f'SELECT id, label FROM "{table}"'):
                        target[str(row[0])] = row[1]
        finally:
            ont.close()

    # -- facts ------------------------------------------------------------
    def facts(self, table: str = "stable_graph", where: str = "", params: tuple = ()) -> Iterator[Fact]:
        cols = set(self.columns(table))
        want = {
            "subject": "subject",
            "predicate": "predicate",
            "object": "object",
            "relationshipId": "relationship_id",
            "relationshipPredicate": "relationship_predicate",
            "confidence": "confidence",
            "timestamp": "timestamp",
            "sources": "sources",
            "sourceDuplicates": "source_key",
        }
        present = [c for c in want if c in cols]
        sql = f'SELECT {", ".join(present)} FROM "{table}"' + (f" WHERE {where}" if where else "")
        for row in self.con.execute(sql, params):
            kw = {want[c]: row[c] for c in present}
            if "timestamp" in kw:
                kw["timestamp"] = cocoa_to_datetime(kw["timestamp"])
            yield Fact(table=table, **kw)

    def count(self, table: str) -> int:
        return self.con.execute(f'SELECT count(*) FROM "{table}"').fetchone()[0]

    # -- convenience ------------------------------------------------------
    def label(self, code: str) -> str:
        return self.predicate_labels.get(code) or self.class_labels.get(code) or code

    def name_of(self, entity: int | str) -> str | None:
        row = self.con.execute(
            "SELECT object FROM stable_graph WHERE subject = ? AND predicate = ? LIMIT 1", (entity, P_NAME)
        ).fetchone()
        return row[0] if row else None

    def classes(self) -> list[tuple[str, str, int]]:
        """(class code, label, entity count) from PS1 facts, largest first."""
        rows = self.con.execute(
            "SELECT object, count(DISTINCT subject) n FROM stable_graph WHERE predicate = ? AND IFNULL(relationshipId, 0) = 0 "
            "GROUP BY object ORDER BY n DESC",
            (P_TYPE,),
        ).fetchall()
        return [(r[0], self.label(r[0]), r[1]) for r in rows]

    def predicates(self) -> list[tuple[str, str, int]]:
        rows = self.con.execute(
            "SELECT predicate, count(*) n FROM stable_graph GROUP BY predicate ORDER BY n DESC"
        ).fetchall()
        return [(r[0], self.label(r[0]), r[1]) for r in rows]

    def entities_of_class(self, class_code: str) -> list[int | str]:
        return [
            r[0]
            for r in self.con.execute(
                "SELECT DISTINCT subject FROM stable_graph WHERE predicate = ? AND object = ? AND IFNULL(relationshipId, 0) = 0",
                (P_TYPE, class_code),
            )
        ]

    def current_user(self) -> int | str | None:
        row = self.con.execute(
            "SELECT subject FROM stable_graph WHERE predicate = ? AND object IN ('true', 1, '1') LIMIT 1",
            (P_IS_CURRENT_USER,),
        ).fetchone()
        return row[0] if row else None

    def describe_entity(self, entity: int | str) -> list[Fact]:
        return list(self.facts("stable_graph", "subject = ?", (entity,)))

    def relationships(self, entity: int | str, table: str = "stable_graph") -> list[dict]:
        """Reified edges of an entity: one dict per (predicate, relationshipId)
        with its qualifiers, e.g. {"predicate": "PS520", "id": 91.., "qualifiers": {"PS407": "+1..", "PS1": "CS.."}}."""
        edges: dict[tuple, dict] = {}
        for f in self.facts(table, "subject = ? AND relationshipId", (entity,)):
            e = edges.setdefault((f.predicate, f.relationship_id),
                                 {"predicate": f.predicate, "id": f.relationship_id, "confidence": f.confidence,
                                  "qualifiers": {}})
            e["qualifiers"][f.relationship_predicate] = f.object
        return list(edges.values())
