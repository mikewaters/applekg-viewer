"""Low-level decoding shared by every reader: timestamps, compression, blobs.

Time encodings found in Apple's stores:
    Cocoa / Core Data   seconds since 2001-01-01 UTC (graph.db, Z*DATE, SEGB)
    Unix seconds        ``seconds_from_1970`` columns (Portrait, Suggestions)
    Unix microseconds   Biome Set provenance ``written_date`` / ``deleted_date``

Blob encodings:
    protobuf            Biome stream records, Set metacontent
    0x01 + LZFSE        Biome Set ``content`` (version byte, then "bvx2"/"bvxn")
    bplist / NSKeyedArchiver   Core Data transformables (e.g. Photos contact dictionary)
    zlib / gzip / JSON  occasional
"""

from __future__ import annotations

import base64
import ctypes
import ctypes.util
import json
import plistlib
import zlib
from datetime import datetime, timedelta, timezone
from typing import Any

from . import protobuf

COCOA_EPOCH = datetime(2001, 1, 1, tzinfo=timezone.utc)
UNIX_EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)


# --- time -------------------------------------------------------------------

def _safe(base: datetime, seconds: float) -> datetime | None:
    try:
        return base + timedelta(seconds=seconds)
    except (OverflowError, ValueError):
        return None


def cocoa(v: Any) -> datetime | None:
    """Cocoa (Core Data) seconds -> aware UTC datetime. 0/None/garbage -> None."""
    if v is None or isinstance(v, (bytes, str)) or not v:
        return None
    return _safe(COCOA_EPOCH, float(v))


def unix(v: Any) -> datetime | None:
    if v is None or isinstance(v, (bytes, str)) or not v:
        return None
    return _safe(UNIX_EPOCH, float(v))


def unix_us(v: Any) -> datetime | None:
    if v is None or isinstance(v, (bytes, str)) or not v:
        return None
    return _safe(UNIX_EPOCH, int(v) / 1_000_000)


def guess_time(v: Any) -> datetime | None:
    """Pick the epoch by magnitude (for columns of unknown encoding)."""
    if v is None or isinstance(v, (bytes, str)) or not v:
        return None
    x = float(v)
    if 1e14 < x < 1e17:
        return unix_us(x)
    if 1e11 < x < 1e14:
        return unix(x / 1000)
    if 1.2e9 < x < 4e9:
        return unix(x)
    if 1e8 < x < 1.2e9:
        return cocoa(x)
    return None


# --- compression ------------------------------------------------------------

_COMPRESSION_LZFSE = 0x801
_libcompression = None


def _lib():
    global _libcompression
    if _libcompression is None:
        path = ctypes.util.find_library("compression") or "/usr/lib/libcompression.dylib"
        lib = ctypes.CDLL(path)
        for name in ("compression_decode_buffer", "compression_encode_buffer"):
            fn = getattr(lib, name)
            fn.restype = ctypes.c_size_t
            fn.argtypes = [ctypes.c_void_p, ctypes.c_size_t, ctypes.c_void_p, ctypes.c_size_t,
                           ctypes.c_void_p, ctypes.c_int]
        _libcompression = lib
    return _libcompression


def lzfse_decompress(b: bytes, max_size: int = 64 << 20) -> bytes:
    """Decompress an LZFSE stream with macOS libcompression."""
    lib = _lib()
    size = max(4096, len(b) * 8)
    while True:
        dst = ctypes.create_string_buffer(size)
        n = lib.compression_decode_buffer(dst, size, b, len(b), None, _COMPRESSION_LZFSE)
        if n == 0:
            raise ValueError("lzfse: not decodable")
        if n < size or size >= max_size:
            return dst.raw[:n]
        size *= 4


def lzfse_compress(b: bytes) -> bytes:
    """For tests: compress with LZFSE."""
    lib = _lib()
    size = len(b) + 1024
    dst = ctypes.create_string_buffer(size)
    n = lib.compression_encode_buffer(dst, size, b, len(b), None, _COMPRESSION_LZFSE)
    if n == 0:
        raise ValueError("lzfse: encode failed")
    return dst.raw[:n]


def is_lzfse(b: bytes) -> bool:
    return b[:3] == b"bvx" and len(b) >= 4 and b[3:4] in (b"2", b"n", b"-", b"1")


def unwrap(b: bytes) -> tuple[str, bytes]:
    """Strip containers (version byte, LZFSE, zlib, gzip). Returns (chain, inner bytes)."""
    chain = []
    for _ in range(3):
        if len(b) > 4 and b[0] in (0, 1, 2) and is_lzfse(b[1:]):
            chain.append(f"v{b[0]}")
            b = b[1:]
        if is_lzfse(b):
            try:
                b = lzfse_decompress(b)
                chain.append("lzfse")
                continue
            except ValueError:
                break
        if b[:2] in (b"\x78\x9c", b"\x78\x01", b"\x78\xda"):
            try:
                b = zlib.decompress(b)
                chain.append("zlib")
                continue
            except zlib.error:
                break
        if b[:2] == b"\x1f\x8b":
            try:
                b = zlib.decompress(b, 47)
                chain.append("gzip")
                continue
            except zlib.error:
                break
        break
    return "+".join(chain), b


# --- plist ------------------------------------------------------------------

def jsonable(v: Any) -> Any:
    """Make plist / protobuf / datetime values JSON-serialisable."""
    if isinstance(v, dict):
        return {str(k): jsonable(x) for k, x in v.items()}
    if isinstance(v, (list, tuple)):
        return [jsonable(x) for x in v]
    if isinstance(v, datetime):
        return v.isoformat()
    if isinstance(v, plistlib.UID):
        return {"$uid": v.data}
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        return {"$bytes": len(b), "b64": base64.b64encode(b[:4096]).decode()}
    if isinstance(v, float) and v != v:
        return None
    return v


def nskeyed_unarchive(obj: dict) -> Any:
    """Resolve an NSKeyedArchiver plist into plain dicts/lists (best effort)."""
    objects = obj.get("$objects", [])

    def res(x: Any, depth: int = 0) -> Any:
        if depth > 40:
            return None
        if isinstance(x, plistlib.UID):
            x = objects[x.data] if x.data < len(objects) else None
            if x == "$null":
                return None
        if isinstance(x, dict):
            if "NS.keys" in x and "NS.objects" in x:
                return {str(res(k, depth + 1)): res(v, depth + 1) for k, v in zip(x["NS.keys"], x["NS.objects"])}
            if "NS.objects" in x:
                return [res(v, depth + 1) for v in x["NS.objects"]]
            if "NS.string" in x:
                return x["NS.string"]
            if "NS.time" in x:
                return cocoa(x["NS.time"])
            if "NS.bytes" in x:
                return x["NS.bytes"]
            return {k: res(v, depth + 1) for k, v in x.items() if k != "$class"}
        return x

    top = obj.get("$top", {})
    root = top.get("root", next(iter(top.values()), None)) if isinstance(top, dict) else None
    return res(root)


def load_plist(b: bytes) -> Any:
    obj = plistlib.loads(b)
    if isinstance(obj, dict) and obj.get("$archiver") == "NSKeyedArchiver":
        return nskeyed_unarchive(obj)
    return obj


# --- blobs ------------------------------------------------------------------

def decode_payload(b: bytes) -> tuple[str, list[protobuf.Field] | None]:
    """Unwrap and protobuf-decode. Returns (container chain, fields or None)."""
    chain, inner = unwrap(b)
    return chain, (protobuf.try_decode(inner) if inner else None)


def decode_blob(b: bytes | None) -> Any:
    """Best-effort JSON-able decode of any blob. Never raises."""
    if b is None:
        return None
    b = bytes(b)
    if not b:
        return ""
    try:
        chain, inner = unwrap(b)
        out: dict[str, Any] = {"$bytes": len(b)}
        if chain:
            out["container"] = chain
        if inner.startswith(b"bplist"):
            out["format"] = "plist"
            out["value"] = jsonable(load_plist(inner))
            return out
        if inner[:1] in (b"{", b"["):
            try:
                out["format"] = "json"
                out["value"] = json.loads(inner)
                return out
            except ValueError:
                pass
        fields = protobuf.try_decode(inner)
        if fields:
            out["format"] = "protobuf"
            out["value"] = protobuf.to_dict(fields)
            return out
        try:
            s = inner.decode("utf-8")
            if s.isprintable():
                out["format"] = "text"
                out["value"] = s
                return out
        except UnicodeDecodeError:
            pass
        out["format"] = "binary"
        out["b64"] = base64.b64encode(inner[:4096]).decode()
        return out
    except Exception as e:  # noqa: BLE001 - decode is best effort
        return {"$bytes": len(b), "format": "error", "error": type(e).__name__}
