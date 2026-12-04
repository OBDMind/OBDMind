"""Value types used by vehicle profiles: decode answers and build request bytes from templates.

Types: u8 s8 u16 s16 u32 s32 (big-endian; add 'le' for little-endian, e.g. u16le), ascii,
hex, date_dmy (day s8, month s8, year s16 big-endian). Optional scale: value * mul / div + add.

Request templates mix hex bytes and typed parameters:
    "2E E1 2D {km:u16}"  with {"km": 10000}  ->  2E E1 2D 27 10
"""

from __future__ import annotations

import re
import struct
from typing import Any, Dict, Mapping, Tuple

_INT = {"u8": "B", "s8": "b", "u16": "H", "s16": "h", "u32": "I", "s32": "i"}


def _fmt(t: str) -> Tuple[str, int]:
    le = t.endswith("le")
    base = t[:-2] if le else t
    if base not in _INT:
        raise ValueError(f"unknown type '{t}'")
    f = ("<" if le else ">") + _INT[base]
    return f, struct.calcsize(f)


def size(t: str) -> int:
    if t == "date_dmy":
        return 4
    return _fmt(t)[1]


def decode(t: str, data: bytes, mul: float = 1, div: float = 1, add: float = 0) -> Any:
    if t == "ascii":
        return data.split(b"\x00")[0].decode("ascii", "replace").strip()
    if t == "hex":
        return data.hex(" ").upper()
    if t == "date_dmy":
        day, month, year = struct.unpack(">bbh", data[:4])
        return f"{year:04d}-{month:02d}-{day:02d}"
    f, n = _fmt(t)
    if len(data) < n:
        raise ValueError(f"{t} needs {n} bytes, got {len(data)}")
    v = struct.unpack(f, data[:n])[0] * mul / div + add
    return int(v) if float(v).is_integer() else round(v, 6)


def encode(t: str, value: Any) -> bytes:
    if t == "date_dmy":
        y, m, d = (int(x) for x in str(value).split("-"))
        return struct.pack(">bbh", d, m, y)
    if t == "hex":
        return bytes.fromhex(str(value).replace(" ", ""))
    f, _ = _fmt(t)
    return struct.pack(f, int(value))


_TOKEN = re.compile(r"\{(\w+):(\w+)\}|([0-9A-Fa-f]{2})|(\s+)")


def render(template: str, params: Mapping[str, Any]) -> bytes:
    """Build request bytes from a template; every {name:type} must be in params."""
    out = bytearray()
    pos = 0
    while pos < len(template):
        m = _TOKEN.match(template, pos)
        if not m:
            raise ValueError(f"bad template near '{template[pos:]}'")
        if m.group(1):
            name, t = m.group(1), m.group(2)
            if name not in params:
                raise KeyError(f"missing parameter '{name}' for template '{template}'")
            out += encode(t, params[name])
        elif m.group(3):
            out.append(int(m.group(3), 16))
        pos = m.end()
    return bytes(out)


def template_params(template: str) -> Dict[str, str]:
    """{name: type} for every parameter in a template."""
    return {m.group(1): m.group(2) for m in _TOKEN.finditer(template) if m.group(1)}
