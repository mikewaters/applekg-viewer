"""Locate synced snapshots and make safe working copies of their databases.

A snapshot is what ``tools/sync-apple-stores.sh`` writes:
``data/snapshots/current/<group>/<relpath>`` plus ``manifest.tsv``. There is
one live copy, ``current``, which every sync updates in place group by group.
Backups (``--backup``) are complete snapshots under ``data/backups/<stamp>``;
older versions of the script wrote timestamped folders under snapshots/.

The raw snapshot is treated as read-only evidence. To query a SQLite
database we copy it (with its -wal/-shm sidecars) into ``data/work/`` and
checkpoint the WAL there, so Apple's originals and the raw snapshot are
never opened for writing.
"""

from __future__ import annotations

import csv
import shutil
import sqlite3
from dataclasses import dataclass
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[2]
DATA_DIR = PROJECT_ROOT / "data"
SNAPSHOTS_DIR = DATA_DIR / "snapshots"
WORK_DIR = DATA_DIR / "work"

SQLITE_MAGIC = b"SQLite format 3\x00"
SIDECARS = ("-wal", "-shm", "-journal")


@dataclass(frozen=True)
class SnapshotFile:
    group: str
    relpath: str
    bytes: int
    mtime_epoch: int
    status: str
    source: str
    path: Path  # location inside the snapshot


@dataclass(frozen=True)
class Snapshot:
    root: Path

    @property
    def name(self) -> str:
        return self.root.name

    def files(self) -> list[SnapshotFile]:
        """Files from manifest.tsv, or a directory walk if there is no manifest."""
        manifest = self.root / "manifest.tsv"
        out: list[SnapshotFile] = []
        if manifest.exists():
            with manifest.open(newline="") as fh:
                for row in csv.DictReader(fh, delimiter="\t"):
                    if row["status"] != "copied":
                        continue
                    out.append(
                        SnapshotFile(
                            group=row["group"],
                            relpath=row["relpath"],
                            bytes=int(row["bytes"] or 0),
                            mtime_epoch=int(row["mtime_epoch"] or 0),
                            status=row["status"],
                            source=row["source"],
                            path=self.root / row["group"] / row["relpath"],
                        )
                    )
            return out
        for p in sorted(self.root.rglob("*")):
            if not p.is_file() or p.parent == self.root:
                continue
            rel = p.relative_to(self.root)
            st = p.stat()
            out.append(
                SnapshotFile(rel.parts[0], str(Path(*rel.parts[1:])), st.st_size, int(st.st_mtime), "copied", "", p)
            )
        return out

    def group_root(self, group: str) -> Path:
        return self.root / group


LIVE_NAME = "current"


def live_snapshots(base: Path = SNAPSHOTS_DIR) -> list[Snapshot]:
    """The snapshots to ingest: the live copy, or (before the first sync with
    the current script) the old timestamped folders."""
    if (base / LIVE_NAME).is_dir():
        return [Snapshot(base / LIVE_NAME)]
    return [Snapshot(p) for p in sorted(base.glob("*T*Z")) if p.is_dir()]


def latest_snapshot(base: Path = SNAPSHOTS_DIR) -> Snapshot:
    if (base / LIVE_NAME).is_dir():
        return Snapshot(base / LIVE_NAME)
    latest = base / "latest"
    if latest.exists():
        return Snapshot(latest.resolve())
    candidates = sorted(p for p in base.glob("*T*Z") if p.is_dir())
    if not candidates:
        raise FileNotFoundError(f"no snapshots under {base}; run tools/sync-apple-stores.sh first")
    return Snapshot(candidates[-1])


def _signature(db_path: Path) -> str:
    """Size and mtime of a database and its sidecars, to tell when it changed."""
    parts = []
    for suffix in ("", *SIDECARS):
        p = db_path.with_name(db_path.name + suffix)
        if p.exists():
            st = p.stat()
            parts.append(f"{suffix or 'db'}:{st.st_size}:{st.st_mtime_ns}")
    return " ".join(parts)


def is_sqlite(path: Path) -> bool:
    try:
        with path.open("rb") as fh:
            return fh.read(16) == SQLITE_MAGIC
    except OSError:
        return False


def working_copy(db_path: Path, snapshot: Snapshot | None = None, work_dir: Path | None = None) -> Path:
    """Copy a snapshot database (and sidecars) to work_dir and fold the WAL in.

    Returns the path of the working copy. Re-uses an existing copy only while
    the snapshot file and its sidecars are unchanged (size and mtime), since
    the live snapshot is updated in place by every sync.
    """
    work_dir = work_dir or WORK_DIR
    if snapshot is not None:
        rel = db_path.relative_to(snapshot.root)
        dest = work_dir / snapshot.name / rel
    else:
        dest = work_dir / "adhoc" / db_path.name
    sig = _signature(db_path)
    stamp = dest.with_name(dest.name + ".source")
    if dest.exists() and stamp.exists() and stamp.read_text() == sig:
        return dest
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(db_path, dest)
    for suffix in SIDECARS:
        side = db_path.with_name(db_path.name + suffix)
        target = dest.with_name(dest.name + suffix)
        if side.exists():
            shutil.copyfile(side, target)
        elif target.exists():
            target.unlink()
    # Fold the WAL into the main file of the *copy* so later opens can be
    # read-only and immutable.
    try:
        con = sqlite3.connect(dest)
        try:
            con.execute("PRAGMA wal_checkpoint(TRUNCATE)")
        finally:
            con.close()
    except sqlite3.DatabaseError:
        pass  # encrypted or damaged; the caller reports the open error
    stamp.write_text(sig)
    return dest


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open a working copy read-only and immutable (no locks, no sidecar writes)."""
    con = sqlite3.connect(f"{Path(path).resolve().as_uri()}?mode=ro&immutable=1", uri=True)
    con.row_factory = sqlite3.Row
    return con
