#!/usr/bin/env python3
"""Is there iPhone data in the Mac's master store? Read-only; prints counts and dates.

    uv run python tools/check_iphone_data.py [path/to/store.duckdb]

Output: device type, OS build, last sync, stream names, record counts and date
ranges. No device names, identifiers or record contents.
"""

from __future__ import annotations

import sys
from pathlib import Path

import duckdb

DEFAULT = Path(__file__).resolve().parents[1] / "data" / "applekg.duckdb"
# Biome's platform numbers, as decoded by iLEAPP (scripts/artifacts/biomeSync.py).
PLATFORM = {0: "unknown", 1: "iPad", 2: "iPhone", 3: "Mac desktop", 4: "Mac laptop", 5: "Apple TV", 6: "Watch",
            7: "HomePod", 8: "Vision"}
PEER = 'biome_sync_sync."DevicePeer"'
VIEWS = {"Siri interaction log": "ip_artifacts_siri_remembers_view.interactions",
         "Siri resolver events": "ip_artifacts_siri_defaultresolverinteractions_view.events"}


def label(p) -> str:
    try:
        return PLATFORM.get(int(p), f"platform {p}")
    except (TypeError, ValueError):
        return "unidentified"


def day(v) -> str:
    return "-" if v is None else str(v)[:10]


def main() -> int:
    db = Path(sys.argv[1]) if len(sys.argv) > 1 else DEFAULT
    con = duckdb.connect(str(db), read_only=True)
    con.execute("SET TimeZone = 'UTC'")

    def q(sql: str, *params):
        return con.execute(sql, list(params)).fetchall()

    snaps = [r[0] for r in q("SELECT DISTINCT snapshot FROM biome_record ORDER BY 1")]
    if not snaps:
        print("No Biome records in the store. Run the sync and `just ingest` first.")
        return 1
    snap = "current" if "current" in snaps else snaps[-1]
    print(f"Snapshot checked: {snap}\n\n1. Devices Biome syncs with")

    peers: dict[str, str] = {}
    try:
        rows = q(f"""SELECT upper(CAST(device_identifier AS VARCHAR)), any_value(platform),
                            any_value(CAST(model AS VARCHAR)), bool_or(coalesce(TRY_CAST("me" AS BIGINT), 0) = 1),
                            max(to_timestamp(TRY_CAST(last_sync_date AS DOUBLE)))
                     FROM {PEER} WHERE snapshot = ? GROUP BY 1 ORDER BY 2, 5 DESC NULLS LAST""", snap)
    except duckdb.Error as e:
        rows = []
        print(f"   cannot read the device list: {type(e).__name__}")
    seen: dict[str, int] = {}
    for ident, platform, build, me, last in rows:
        kind = label(platform)
        seen[kind] = seen.get(kind, 0) + 1
        peers[ident] = f"{kind} #{seen[kind]}"
        print(f"   {peers[ident]:<16} build {build or '-':<12} last sync {day(last)}{'  (this device)' if me else ''}")

    print("\n2. Biome records that came from other devices")
    rows = q("""SELECT upper(device), stream,
                       count(*) FILTER (state = 'Written' AND origin NOT LIKE '%tombstone%'),
                       count(*) FILTER (state <> 'Written' OR origin LIKE '%tombstone%'), min(ts), max(ts)
                FROM biome_record WHERE snapshot = ? AND origin LIKE 'remote%'
                GROUP BY 1, 2 ORDER BY 1, 3 DESC, 2""", snap)
    live = {"iPhone": 0, "unidentified": 0}
    current = None
    for ident, stream, n, gone, first, last in rows:
        name = peers.get(ident, "unidentified device")
        if ident != current:
            print(f"   {name}")
            current = ident
        kind = "iPhone" if name.startswith("iPhone") else "unidentified" if name.startswith("unid") else None
        if kind:
            live[kind] += n
        print(f"      {stream:<48} {n:>8} live {gone:>8} deleted   {day(first)} to {day(last)}")
    if not rows:
        print("   none")

    print("\n3. Knowledge-graph views that record a device")
    for title, table in VIEWS.items():
        try:
            for local, platform, n in q(f"""SELECT "isLocal", "devicePlatform", count(*) FROM {table}
                                            WHERE snapshot = ? GROUP BY ALL ORDER BY 3 DESC""", snap):
                where = "this Mac" if str(local).lower() in ("1", "true") else f"another device: {label(platform)}"
                print(f"   {title:<24} {n:>8}  {where}")
        except duckdb.Error as e:
            print(f"   {title:<24} not available ({type(e).__name__})")

    print("\nResult: ", end="")
    if live["iPhone"]:
        print(f"YES, {live['iPhone']} live Biome records from an iPhone.")
    elif live["unidentified"]:
        print(f"UNCLEAR, {live['unidentified']} live remote records from a device that is not in the device list.")
    else:
        print("NO live Biome records from an iPhone in this copy.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
