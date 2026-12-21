"""Read Biome SEGB stream files (v1 and v2) via ccl_segb, and decode payloads.

Biome layout (macOS 13+):
    Biome/streams/<restricted|public>/<StreamName>/local/<segment>
    Biome/streams/<restricted|public>/<StreamName>/remote/<deviceId>/<segment>
    Biome/streams/<restricted|public>/<StreamName>/tombstone/<segment>

SEGB v1: 56-byte header ending in b"SEGB"; records have a 32-byte header with
two Cocoa timestamps, 8-byte aligned. SEGB v2: header starts with b"SEGB",
entry count and creation time; a 16-byte-per-entry trailer at the end of the
file holds end offset, state and timestamp; records are 4-byte aligned.
Payloads are usually protobuf.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path

from ccl_segb import ccl_segb1, ccl_segb2

from . import protobuf


@dataclass(frozen=True)
class StreamLocation:
    stream: str  # e.g. App.InFocus
    visibility: str  # restricted | public | ''
    origin: str  # local | remote | tombstone | ''
    device: str  # remote device id, else ''


@dataclass(frozen=True)
class BiomeRecord:
    file: Path
    location: StreamLocation
    segb_version: int
    offset: int
    state: str  # Written | Deleted | Unknown
    timestamp: datetime | None  # creation time (v2) or timestamp1 (v1), UTC
    timestamp2: datetime | None  # v1 only
    crc_ok: bool
    data: bytes

    def decoded(self) -> list[protobuf.Field] | None:
        return protobuf.try_decode(self.data)


def segb_version(path: Path) -> int | None:
    """1 or 2 if the file is SEGB, else None."""
    try:
        if ccl_segb2.file_matches_segbv2_signature(path):
            return 2
        if ccl_segb1.file_matches_segbv1_signature(path):
            return 1
    except OSError:
        return None
    return None


_ORIGINS = ("local", "remote", "tombstone")
_VISIBILITIES = ("restricted", "public")


def locate(path: Path) -> StreamLocation:
    """Stream name, visibility, origin and device from a segment path.

    Handles ``streams/<vis>/<Stream>/<origin>/...`` (Biome),
    ``streams/<Stream>/<origin>/...`` (PersonalizationPortrait) and a bare
    ``<Stream>/<origin>/<segment>``.
    """
    parts = Path(path).parts[:-1]  # drop the segment file name
    start = 0
    if "streams" in parts:
        start = len(parts) - parts[::-1].index("streams")
    # The first origin folder after the stream name; tombstone segments nest
    # under it: <Stream>/local/tombstone/<seg>, <Stream>/remote/<dev>/tombstone/<seg>.
    idx = next((i for i in range(start + 1, len(parts)) if parts[i] in _ORIGINS), None)
    if idx is None:
        return StreamLocation(Path(path).parent.name, "", "", "")
    origin = parts[idx]
    stream = parts[idx - 1]
    visibility = parts[idx - 2] if idx - 2 >= 0 and parts[idx - 2] in _VISIBILITIES else ""
    device = parts[idx + 1] if origin == "remote" and idx + 1 < len(parts) else ""
    if "tombstone" in parts[idx + 1:]:
        origin += "/tombstone"
    return StreamLocation(stream, visibility, origin, device)


def _utc(dt: datetime | None) -> datetime | None:
    # ccl_segb returns naive datetimes on the Cocoa epoch, which is UTC.
    return dt.replace(tzinfo=timezone.utc) if dt is not None else None


def read_file(path: Path) -> Iterator[BiomeRecord]:
    version = segb_version(path)
    if version is None:
        raise ValueError(f"not a SEGB file: {path}")
    loc = locate(path)
    if version == 1:
        for r in ccl_segb1.read_segb1_file(path):
            yield BiomeRecord(path, loc, 1, r.data_start_offset, r.state.name, _utc(r.timestamp1),
                              _utc(r.timestamp2), r.crc_passed, r.data)
    else:
        for r in ccl_segb2.read_segb2_file(path):
            yield BiomeRecord(path, loc, 2, r.data_start_offset, r.metadata.state.name,
                              _utc(r.metadata.creation), None, r.crc_passed, r.data)


def iter_streams(biome_root: Path) -> Iterator[Path]:
    """Every SEGB file under a Biome folder, in path order."""
    for p in sorted(biome_root.rglob("*")):
        if p.is_file() and segb_version(p) is not None:
            yield p
