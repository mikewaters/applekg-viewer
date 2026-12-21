"""Masking for anything printed from a snapshot.

These helpers are the only path by which row values leave the local machine
(through Claude's tool output). By default free text is masked entirely;
only codes and identifiers survive (PS33, SB104, com.apple.Safari, numbers,
timestamps). ``reveal=True`` shows short, truncated text but still masks
e-mail addresses, phone numbers and URL paths.
"""

from __future__ import annotations

import re
from typing import Any

from . import protobuf

MAX_ROWS = 10  # hard cap for any peek
MAX_TEXT = 40  # characters shown with reveal=True
MAX_OUTPUT = 12_000  # characters per command, hard cap

_EMAIL = re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+")
_PHONE = re.compile(r"\+?\d[\d\s().-]{6,}\d")
_URL = re.compile(r"\b([a-z][a-z0-9+.-]*://[^/\s]+)[^\s]*", re.I)
# Codes and identifiers: no spaces, and either a digit, '_' or ':' (PS33,
# nm_age, 2025-01-02, UUIDs) or reverse-DNS with 2+ dots (com.apple.Safari).
# "first.last" or "Jean-Luc" do not qualify and are masked.
_IDENT = re.compile(r"^(?:(?=.*[\d_:])[A-Za-z0-9_.:/-]{1,64}|[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+){2,})$")
_ISO_DATE = re.compile(r"^\d{4}-\d{2}-\d{2}([T ][\d:.]+(Z|[+-]\d{2}:?\d{2})?)?$")
_WORDS_OK = {"true", "false", "yes", "no", "null", "none", "local", "remote", "person", "event"}


def _scrub(s: str) -> str:
    s = _EMAIL.sub("<email>", s)
    s = _URL.sub(lambda m: m.group(1) + "/…", s)
    s = _PHONE.sub("<phone>", s)
    return s


def text(s: str, reveal: bool = False) -> str:
    if s.lower() in _WORDS_OK or _ISO_DATE.match(s):
        return s
    if _EMAIL.fullmatch(s):
        return "<email>"
    if _PHONE.fullmatch(s):
        return "<phone>"
    if _IDENT.match(s) and not _PHONE.fullmatch(s):
        return s
    if not reveal:
        return f"<text len={len(s)}>"
    t = _scrub(s)
    return t if len(t) <= MAX_TEXT else t[:MAX_TEXT] + f"…(+{len(t) - MAX_TEXT})"


def value(v: Any, reveal: bool = False) -> Any:
    if v is None or isinstance(v, (bool, int, float)):
        return v
    if isinstance(v, str):
        return text(v, reveal)
    if isinstance(v, (bytes, bytearray, memoryview)):
        b = bytes(v)
        fields = protobuf.try_decode(b) if b else None
        if fields:
            return {"blob": len(b), "protobuf_shape": protobuf.shape(fields)}
        if len(b) > 1 and b[0] in (0, 1, 2):  # version byte + protobuf (Biome Set content)
            fields = protobuf.try_decode(b[1:])
            if fields:
                return {"blob": len(b), "version_byte": b[0], "protobuf_shape": protobuf.shape(fields)}
        return f"<blob {len(b)} B {sniff(b)}>"
    return f"<{type(v).__name__}>"


_MAGIC = [(b"bplist", "bplist"), (b"bvx2", "lzfse"), (b"bvxn", "lzfse"), (b"bvx-", "lzfse-raw"),
          (b"\x78\x9c", "zlib"), (b"\x78\x01", "zlib"), (b"\x78\xda", "zlib"), (b"\x1f\x8b", "gzip"),
          (b"\x28\xb5\x2f\xfd", "zstd"), (b"\x04\x22\x4d\x18", "lz4"), (b"{", "json?"), (b"[", "json?"),
          (b"SEGB", "segb"), (b"\x89PNG", "png"), (b"\xff\xd8", "jpeg")]


def sniff(b: bytes) -> str:
    """Name a blob's container format from its magic bytes (no content shown)."""
    for magic, name in _MAGIC:
        if b.startswith(magic):
            return name
    return "head=" + b[:4].hex()


def fields(fs: list[protobuf.Field], reveal: bool = False) -> list[dict]:
    out = []
    for f in fs:
        v = f.value
        if isinstance(v, list):
            v = fields(v, reveal)
        elif isinstance(v, (bytes, bytearray)):
            v = f"<bytes {len(v)}>"
        elif isinstance(v, str):
            v = text(v, reveal)
        out.append({"f": f.number, "v": v})
    return out


def clamp_rows(n: int) -> int:
    return max(1, min(int(n), MAX_ROWS))


def cap_output(s: str) -> str:
    if len(s) <= MAX_OUTPUT:
        return s
    return s[:MAX_OUTPUT] + f"\n… output truncated at {MAX_OUTPUT} characters"
