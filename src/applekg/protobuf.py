"""Schema-less protobuf wire-format decoder.

Biome records are protobuf messages whose .proto files Apple does not ship.
This decoder walks the wire format and guesses at length-delimited fields:
UTF-8 text first, then a nested message, else raw bytes. It is the same
heuristic `protoc --decode_raw` uses, and good enough to find strings,
timestamps and identifiers in an unknown stream.
"""

from __future__ import annotations

import struct
from dataclasses import dataclass
from typing import Any

VARINT, I64, LEN, SGROUP, EGROUP, I32 = 0, 1, 2, 3, 4, 5


class DecodeError(ValueError):
    pass


@dataclass(frozen=True)
class Field:
    number: int
    wire_type: int
    value: Any  # int | float | str | bytes | list[Field]

    def to_json(self) -> dict[str, Any]:
        v = self.value
        if isinstance(v, list):
            v = [f.to_json() for f in v]
        elif isinstance(v, bytes):
            v = {"hex": v.hex()}
        return {"field": self.number, "wire": self.wire_type, "value": v}


def read_varint(buf: bytes, pos: int) -> tuple[int, int]:
    result = shift = 0
    while True:
        if pos >= len(buf):
            raise DecodeError("truncated varint")
        b = buf[pos]
        pos += 1
        result |= (b & 0x7F) << shift
        if not b & 0x80:
            return result, pos
        shift += 7
        if shift > 63:
            raise DecodeError("varint too long")


def _looks_like_text(raw: bytes) -> str | None:
    if not raw:
        return ""
    try:
        s = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    # Real strings in these payloads carry no C0 control bytes; a nested
    # message almost always does (its tag and length bytes).
    if any(ord(ch) < 0x20 and ch not in "\t\n\r" for ch in s):
        return None
    printable = sum(ch.isprintable() or ch in "\t\n\r" for ch in s)
    return s if printable / len(s) > 0.9 else None


def decode(buf: bytes, depth: int = 0, max_depth: int = 12) -> list[Field]:
    """Decode a message. Raises DecodeError if buf is not valid wire format."""
    fields: list[Field] = []
    pos = 0
    while pos < len(buf):
        key, pos = read_varint(buf, pos)
        number, wt = key >> 3, key & 7
        if number == 0:
            raise DecodeError("field number 0")
        if wt == VARINT:
            v, pos = read_varint(buf, pos)
            fields.append(Field(number, wt, v))
        elif wt == I64:
            if pos + 8 > len(buf):
                raise DecodeError("truncated fixed64")
            (d,) = struct.unpack_from("<d", buf, pos)
            fields.append(Field(number, wt, d))
            pos += 8
        elif wt == I32:
            if pos + 4 > len(buf):
                raise DecodeError("truncated fixed32")
            (f,) = struct.unpack_from("<f", buf, pos)
            fields.append(Field(number, wt, f))
            pos += 4
        elif wt == LEN:
            n, pos = read_varint(buf, pos)
            if pos + n > len(buf):
                raise DecodeError("truncated length-delimited field")
            raw = buf[pos : pos + n]
            pos += n
            fields.append(Field(number, wt, _decode_len(raw, depth, max_depth)))
        else:
            raise DecodeError(f"unsupported wire type {wt}")
    return fields


def _decode_len(raw: bytes, depth: int, max_depth: int) -> Any:
    text = _looks_like_text(raw)
    if depth < max_depth and raw:
        try:
            nested = decode(raw, depth + 1, max_depth)
        except DecodeError:
            nested = None
        # Prefer text when the bytes are plainly readable: short ASCII strings
        # often also parse as a (meaningless) nested message.
        if nested is not None and text is None:
            return nested
    if text is not None:
        return text
    return raw


def try_decode(buf: bytes) -> list[Field] | None:
    try:
        return decode(buf)
    except DecodeError:
        return None


def to_json(fields: list[Field]) -> list[dict[str, Any]]:
    return [f.to_json() for f in fields]


def strings(fields: list[Field], prefix: str = "") -> list[tuple[str, str]]:
    """Flatten to (path, text) pairs, e.g. ('1.3', 'com.apple.Safari')."""
    out: list[tuple[str, str]] = []
    for f in fields:
        path = f"{prefix}{f.number}"
        if isinstance(f.value, list):
            out.extend(strings(f.value, path + "."))
        elif isinstance(f.value, str):
            out.append((path, f.value))
    return out


def shape(fields: list[Field], prefix: str = "") -> dict[str, str]:
    """Field path -> type name, with no values. Safe to put in a spec."""
    out: dict[str, str] = {}
    names = {VARINT: "varint", I64: "fixed64/double", I32: "fixed32/float"}
    for f in fields:
        path = f"{prefix}{f.number}"
        if isinstance(f.value, list):
            out.setdefault(path, "message")
            out.update(shape(f.value, path + "."))
        elif isinstance(f.value, str):
            out.setdefault(path, "string")
        elif isinstance(f.value, bytes):
            out.setdefault(path, "bytes")
        else:
            out.setdefault(path, names.get(f.wire_type, str(f.wire_type)))
    return out


def to_dict(fields: list[Field]) -> dict[str, Any]:
    """Compact JSON form keyed by field number: {"1": "x", "4": {"1": 2}}.

    A field that occurs more than once becomes a list. Bytes become
    {"hex": ...}. This is the form stored in DuckDB, so a value is reachable
    as json_extract(decoded, '$."4"."1"').
    """
    out: dict[str, Any] = {}
    for f in fields:
        v = f.value
        if isinstance(v, list):
            v = to_dict(v)
        elif isinstance(v, bytes):
            v = {"hex": v.hex()}
        k = str(f.number)
        if k in out:
            if isinstance(out[k], list) and getattr(out[k], "_repeated", False):
                out[k].append(v)
            else:
                lst = _Repeated([out[k], v])
                out[k] = lst
        else:
            out[k] = v
    return out


class _Repeated(list):
    _repeated = True


def get(fields: list[Field] | None, *path: int) -> Any:
    """First value at a field-number path, e.g. get(fs, 4, 1)."""
    cur: Any = fields
    for n in path:
        if not isinstance(cur, list):
            return None
        cur = next((f.value for f in cur if isinstance(f, Field) and f.number == n), None)
    return cur
