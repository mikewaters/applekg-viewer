"""Build a schema-level inventory of a snapshot: no personal values.

Output: inventory/<snapshot>.json and .md (outside data/, because it holds no values). The Markdown is meant to be
pasted into (or linked from) SPEC.md.
"""

from __future__ import annotations

import json
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path

from . import biome_sets, protobuf, segb
from .snapshot import PROJECT_ROOT, Snapshot, is_sqlite, working_copy
from .sqlite_introspect import describe

INVENTORY_DIR = PROJECT_ROOT / "inventory"  # schema only; outside data/ so it can be read
SIDECAR_SUFFIXES = ("-wal", "-shm", "-journal")
SHAPE_SAMPLE = 200  # records per stream used to infer protobuf field shape


@dataclass
class StreamStats:
    stream: str
    visibility: str
    files: int = 0
    bytes: int = 0
    records: int = 0
    states: Counter = field(default_factory=Counter)
    origins: Counter = field(default_factory=Counter)
    versions: Counter = field(default_factory=Counter)
    crc_failures: int = 0
    protobuf_ok: int = 0
    first: datetime | None = None
    last: datetime | None = None
    shape: dict[str, str] = field(default_factory=dict)
    _shaped: int = 0

    def to_json(self) -> dict:
        return {
            "stream": self.stream,
            "visibility": self.visibility,
            "files": self.files,
            "bytes": self.bytes,
            "records": self.records,
            "states": dict(self.states),
            "origins": dict(self.origins),
            "segb_versions": {str(k): v for k, v in self.versions.items()},
            "crc_failures": self.crc_failures,
            "protobuf_decodable": self.protobuf_ok,
            "first": self.first.isoformat() if self.first else None,
            "last": self.last.isoformat() if self.last else None,
            "field_shape": dict(sorted(self.shape.items(), key=lambda kv: [int(x) for x in kv[0].split(".")])),
        }


def classify(path: Path) -> str:
    if path.name.endswith(SIDECAR_SUFFIXES):
        return "sqlite-sidecar"
    if is_sqlite(path):
        return "sqlite"
    v = segb.segb_version(path)
    if v:
        return f"segb{v}"
    try:
        head = path.open("rb").read(8)
    except OSError:
        return "unreadable"
    if head.startswith(b"bplist"):
        return "plist-binary"
    if head.startswith(b"<?xml"):
        return "plist-xml" if path.suffix == ".plist" else "xml"
    if head[:1] in (b"{", b"["):
        return "json"
    return path.suffix.lstrip(".").lower() or "other"


def build(snapshot: Snapshot) -> dict:
    files = snapshot.files()
    kinds: dict[str, Counter] = defaultdict(Counter)
    other_files: dict[str, list[dict]] = defaultdict(list)
    databases: list[dict] = []
    streams: dict[tuple[str, str], StreamStats] = {}

    for f in files:
        if not f.path.exists():
            continue
        kind = classify(f.path)
        kinds[f.group][kind] += 1
        if kind == "sqlite":
            wc = working_copy(f.path, snapshot)
            info = describe(wc).to_json()
            info["path"] = f.relpath
            info["group"] = f.group
            info["bytes"] = f.bytes
            databases.append(info)
        elif kind.startswith("segb"):
            _add_stream(streams, f.path, f.bytes)
        elif kind != "sqlite-sidecar":
            other_files[f.group].append({"path": _safe_path(f.relpath), "kind": kind, "bytes": f.bytes})

    sets = [_set_stats(f.path, snapshot) for f in files
            if f.path.exists() and f.path.name == "Set.db" and "sets" in f.path.parts]

    meta = {}
    meta_file = snapshot.root / "snapshot.txt"
    if meta_file.exists():
        for line in meta_file.read_text().splitlines():
            if "=" in line:
                k, v = line.split("=", 1)
                meta[k] = v
    meta.pop("user_home", None)
    return {
        "snapshot": snapshot.name,
        "meta": meta,
        "kinds": {g: dict(c) for g, c in kinds.items()},
        "databases": databases,
        "streams": [s.to_json() for s in sorted(streams.values(), key=lambda s: -s.bytes)],
        "sets": sets,
        "other_files": other_files,
    }


def _merge_shape(target: dict, fields) -> None:
    if fields:
        for k, v in protobuf.shape(fields).items():
            target.setdefault(k, v)


def _sorted_shape(shape: dict) -> dict:
    return dict(sorted(shape.items(), key=lambda kv: [int(x) for x in kv[0].split(".")]))


def _set_stats(path: Path, snapshot: Snapshot) -> dict:
    loc = biome_sets.locate_set(path)
    out = {"set": loc.set_name, "associated_set": loc.associated_set, "source_identifier": loc.source_identifier,
           "key": loc.key, "items": 0, "live": 0, "containers": Counter(), "first": None, "last": None,
           "content_shape": {}, "meta_shape": {}, "field_columns": []}
    try:
        wc = working_copy(path, snapshot)
        shaped = 0
        for it in biome_sets.read_set(wc, loc):
            out["items"] += 1
            if it.deleted_at is None:
                out["live"] += 1
            if it.fields:
                out["field_columns"] = sorted(set(out["field_columns"]) | set(it.fields))
            t = it.written_at
            if t:
                out["first"] = min(out["first"] or t, t)
                out["last"] = max(out["last"] or t, t)
            if it.content:
                chain, cf = biome_sets.codec.decode_payload(it.content)
                out["containers"][chain or "raw"] += 1
                if shaped < SHAPE_SAMPLE and cf:
                    _merge_shape(out["content_shape"], cf)
            if shaped < SHAPE_SAMPLE:
                _merge_shape(out["meta_shape"], it.metacontent_fields())
                shaped += 1
    except Exception as e:  # noqa: BLE001
        out["error"] = type(e).__name__
    out["containers"] = dict(out["containers"])
    out["content_shape"] = _sorted_shape(out["content_shape"])
    out["meta_shape"] = _sorted_shape(out["meta_shape"])
    for k in ("first", "last"):
        out[k] = out[k].isoformat() if out[k] else None
    return out


def _safe_path(rel: str) -> str:
    """File names can carry personal text; mask components that are not identifiers."""
    from .redact import text

    return "/".join(text(part) for part in Path(rel).parts)


def _add_stream(streams: dict, path: Path, size: int) -> None:
    loc = segb.locate(path)
    key = (loc.visibility, loc.stream)
    st = streams.setdefault(key, StreamStats(loc.stream, loc.visibility))
    st.files += 1
    st.bytes += size
    st.origins[loc.origin or "?"] += 1
    try:
        for rec in segb.read_file(path):
            st.records += 1
            st.versions[rec.segb_version] += 1
            st.states[rec.state] += 1
            if not rec.crc_ok:
                st.crc_failures += 1
            if rec.timestamp:
                st.first = min(st.first or rec.timestamp, rec.timestamp)
                st.last = max(st.last or rec.timestamp, rec.timestamp)
            fields = rec.decoded() if rec.data else None
            if fields is not None:
                st.protobuf_ok += 1
                if st._shaped < SHAPE_SAMPLE:
                    st._shaped += 1
                    for k, v in protobuf.shape(fields).items():
                        st.shape.setdefault(k, v)
    except Exception as e:  # damaged segment: count it, keep going
        st.states[f"error:{type(e).__name__}"] += 1


def _fmt_bytes(n: int) -> str:
    for unit in ("B", "KiB", "MiB", "GiB"):
        if n < 1024:
            return f"{n:.0f} {unit}" if unit == "B" else f"{n:.1f} {unit}"
        n /= 1024
    return f"{n:.1f} TiB"


def to_markdown(inv: dict) -> str:
    out = [f"# Inventory of snapshot {inv['snapshot']}", ""]
    for k, v in inv["meta"].items():
        out.append(f"- **{k}**: {v}")
    out += ["", "## File kinds by group", "", "| group | kinds |", "|---|---|"]
    for g, c in inv["kinds"].items():
        out.append(f"| {g} | " + ", ".join(f"{k}: {n}" for k, n in sorted(c.items())) + " |")

    out += ["", "## SQLite databases", ""]
    for db in sorted(inv["databases"], key=lambda d: (d["group"], d["path"])):
        out.append(f"### `{db['group']}/{db['path']}`")
        out.append("")
        out.append(f"Size {_fmt_bytes(db['bytes'])}; user_version {db.get('user_version')}.")
        if not db["ok"]:
            out += [f"Could not open: {db['error']}", ""]
            continue
        out += ["", "| table | kind | rows | columns |", "|---|---|---:|---|"]
        for t in db["tables"]:
            cols = ", ".join(c["name"] + (f" {c['type']}" if c["type"] else "") for c in t["columns"])
            rows = "" if t["rows"] is None else t["rows"]
            out.append(f"| {t['name']} | {t['kind']} | {rows} | {cols} |")
        out.append("")

    out += ["## Biome streams", "", "| stream | vis | files | size | records | states | first | last | pb ok |",
            "|---|---|---:|---:|---:|---|---|---|---:|"]
    for s in inv["streams"]:
        states = ", ".join(f"{k} {v}" for k, v in s["states"].items())
        first = (s["first"] or "")[:10]
        last = (s["last"] or "")[:10]
        out.append(
            f"| {s['stream']} | {s['visibility']} | {s['files']} | {_fmt_bytes(s['bytes'])} | {s['records']} | "
            f"{states} | {first} | {last} | {s['protobuf_decodable']} |"
        )
    out += ["", "### Stream field shapes (protobuf paths, sampled)", ""]
    for s in inv["streams"]:
        if s["field_shape"]:
            shape = ", ".join(f"{k}:{v}" for k, v in s["field_shape"].items())
            out.append(f"- **{s['stream']}**: {shape}")
    out += ["", "## Biome Sets", "", "| set | items | live | containers | first | last | indexed fields |",
            "|---|---:|---:|---|---|---|---|"]
    for st in sorted(inv.get("sets", []), key=lambda x: -x["items"]):
        cont = ", ".join(f"{k} {v}" for k, v in st["containers"].items())
        out.append(f"| {st['key']} | {st['items']} | {st['live']} | {cont} | {(st['first'] or '')[:10]} | "
                   f"{(st['last'] or '')[:10]} | {' '.join(st['field_columns'])} |")
    out += ["", "### Set field shapes (protobuf paths, sampled)", ""]
    for st in inv.get("sets", []):
        if st["content_shape"] or st["meta_shape"]:
            c = ", ".join(f"{k}:{v}" for k, v in st["content_shape"].items())
            m = ", ".join(f"{k}:{v}" for k, v in st["meta_shape"].items())
            out.append(f"- **{st['key']}**: content {{{c}}}; meta {{{m}}}")
    out += ["", "## Other files", ""]
    for g, items in inv["other_files"].items():
        kinds = Counter(i["kind"] for i in items)
        out.append(f"- **{g}**: " + ", ".join(f"{k} {n}" for k, n in kinds.most_common()))
    return "\n".join(out) + "\n"


def write(snapshot: Snapshot, out_dir: Path = INVENTORY_DIR) -> tuple[Path, Path]:
    inv = build(snapshot)
    out_dir.mkdir(parents=True, exist_ok=True)
    j = out_dir / f"{snapshot.name}.json"
    m = out_dir / f"{snapshot.name}.md"
    j.write_text(json.dumps(inv, indent=2, default=str))
    m.write_text(to_markdown(inv))
    return j, m
