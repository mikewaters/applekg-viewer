"""Field names for protobuf payloads we have identified, by stream or set.

Payloads are decoded schema-less (field numbers only). This registry names
the fields we have confirmed from masked samples of real data on macOS 27.2
(see SPEC.md section 9). Anything not listed stays a number. Paths use dots
for nesting, as in protobuf.shape(): "6.3" is field 3 inside field 6.

Use:
    named("App.InFocus", protobuf.to_dict(fields))
    -> {"starting": 1, "absolute_time": 8.17e8, "bundle_id": "...", ...}
"""

from __future__ import annotations

from typing import Any

# Biome SEGB streams: record payload.
STREAMS: dict[str, dict[str, str]] = {
    "App.InFocus": {
        "2": "flag_2",
        "3": "starting",          # 1 = app came to the foreground, 0 = left it
        "4": "absolute_time",     # Cocoa seconds
        "6": "bundle_id",
        "9": "short_version",
        "10": "build_version",
    },
}

# Biome Sets: "content" and "meta" payloads, and indexed "fields" columns.
SETS: dict[str, dict[str, dict[str, str]]] = {
    "App.InstalledApp": {
        "content": {"1": "bundle_id", "3": "name"},
        "meta": {"1": "bundle_id", "2": "version"},
    },
    "App.Intents.IndexedEntity": {
        "content": {"1": "type_identifier"},
        "meta": {"1": "entity_id", "4": "type_identifier", "6": "entity_id_2"},
        "fields": {"FB9FC": "type_identifier", "FB9FE": "entity_id"},
    },
}


def _walk(d: Any, names: dict[str, str], prefix: str, out: dict[str, Any]) -> None:
    if not isinstance(d, dict):
        return
    for k, v in d.items():
        path = f"{prefix}{k}"
        if path in names:
            out[names[path]] = v
        if isinstance(v, dict):
            _walk(v, names, path + ".", out)


def named(stream: str, decoded: dict[str, Any] | None) -> dict[str, Any]:
    """Pick the named fields out of a field-number dict (protobuf.to_dict form)."""
    out: dict[str, Any] = {}
    _walk(decoded or {}, STREAMS.get(stream, {}), "", out)
    return out


def named_set(set_name: str, part: str, decoded: dict[str, Any] | None) -> dict[str, Any]:
    """part: "content", "meta" or "fields"."""
    names = SETS.get(set_name, {}).get(part, {})
    out: dict[str, Any] = {}
    if part == "fields":
        return {names.get(k, k): v for k, v in (decoded or {}).items()}
    _walk(decoded or {}, names, "", out)
    return out
