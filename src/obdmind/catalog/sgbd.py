"""
Readable identifier catalogue from BMW SGBD documentation (Markdown renderings of SGBD files, kept
in the private data folder: <data>/bmw/sgbd/**/<NAME>.md, never in the repository).

The SG_FUNKTIONEN table lists each function: ARG (name), ID (DID), RESULTNAME, INFO, EINHEIT
(unit), L/H (byte order), DATENTYP, MUL, DIV, ADD, SERVICE (22 read / 2E write / 31 routine),
RES_TABELLE (a RES_0x..._D table when the answer has several fields). Answers are decoded with
those types and scaling: value * MUL / DIV + ADD.

Byte order: "low" = Intel (little-endian); "high" or "-" = Motorola (big-endian), the UDS
convention. A wrong guess shows up as an implausible value (e.g. a year of -5625).

Usage:
    python -m obdmind.catalog.sgbd MRBMSMP1            # list readable DIDs
    python -m obdmind.catalog.sgbd mevd172 --json out.json
"""

from __future__ import annotations

import argparse
import json
import pathlib
import re
import struct
from typing import Any, Dict, List, Optional

from .. import paths

TYPE_FMT = {
    "unsigned char": "B", "signed char": "b",
    "unsigned int": "H", "signed int": "h",
    "unsigned long": "I", "signed long": "i",
    "motorola float": "f", "intel float": "f", "float": "f", "double": "d",
}


def find_sgbd(name: str, make: str = "bmw") -> pathlib.Path:
    for p in paths.find_data(make, "sgbd", "*.md"):
        if p.stem.lower() == name.lower():
            return p
    raise FileNotFoundError(f"SGBD doc '{name}' not found under <data>/{make}/sgbd/ "
                            f"(data folders: {', '.join(str(d) for d in paths.data_dirs()) or 'none'})")


def available(make: str = "bmw") -> list:
    return sorted(p.stem for p in paths.find_data(make, "sgbd", "*.md"))


def _tables(text: str) -> Dict[str, List[Dict[str, str]]]:
    """Parse every '### NAME' markdown table into a list of row dicts keyed by header."""
    tables: Dict[str, List[Dict[str, str]]] = {}
    name: Optional[str] = None
    header: Optional[List[str]] = None
    for line in text.splitlines():
        if line.startswith("### "):
            name, header = line[4:].strip(), None
            continue
        if name is None or not line.startswith("|"):
            if header is not None and line.strip() == "":
                name, header = None, None
            continue
        cells = [c.strip() for c in line.strip().strip("|").split("|")]
        if header is None:
            header = cells
            tables[name] = []
        elif set(cells) <= {"---", ""}:
            continue
        elif len(cells) == len(header):
            tables[name].append(dict(zip(header, cells)))
    return tables


def _num(s: str, default: float) -> float:
    try:
        return float(s)
    except (TypeError, ValueError):
        return default


def _field(row: Dict[str, str], name_key: str) -> Dict[str, Any]:
    return {
        "name": row.get(name_key, "-"),
        "unit": row.get("EINHEIT", "-"),
        "order": row.get("L/H", "-"),
        "type": row.get("DATENTYP", "-"),
        "mul": _num(row.get("MUL"), 1.0),
        "div": _num(row.get("DIV"), 1.0),
        "add": _num(row.get("ADD"), 0.0),
        "info": row.get("INFO", ""),
    }


def load_catalog(name: str, make: str = "bmw") -> Dict[str, Any]:
    path = find_sgbd(name, make)
    text = path.read_text(encoding="utf-8")
    tables = _tables(text)
    upper = {k.upper(): v for k, v in tables.items()}
    m = re.search(r"^\| ECU \| (.+?) \|", text, re.M)
    dids = []
    for row in tables.get("SG_FUNKTIONEN", []):
        if "22" not in row.get("SERVICE", "").split(";"):
            continue
        try:
            did = int(row["ID"], 16)
        except (KeyError, ValueError):
            continue
        res = row.get("RES_TABELLE", "-")
        if res not in ("", "-"):
            fields = [_field(r, "RESULTNAME") for r in upper.get(res.upper(), [])]
        else:
            fields = [_field(row, "RESULTNAME")]
        dids.append({"did": did, "name": row.get("ARG", ""), "info": row.get("INFO", ""), "fields": fields})
    return {"source": path.stem, "ecu": m.group(1) if m else "?", "dids": dids}


def _size(ftype: str) -> Optional[int]:
    t = ftype.lower()
    if t in TYPE_FMT:
        return struct.calcsize(TYPE_FMT[t])
    m = re.fullmatch(r"data\[(\d+)\]", t)
    if m:
        return int(m.group(1))
    return None


def decode(entry: Dict[str, Any], data: bytes) -> List[Dict[str, Any]]:
    """Decode a positive 0x22 answer's data bytes into the catalogue's fields, in order."""
    out: List[Dict[str, Any]] = []
    pos = 0
    for f in entry["fields"]:
        t = f["type"].lower()
        if t in ("", "-"):
            out.append({"name": f["name"], "raw": data[pos:].hex(" ").upper()})
            break
        ms = re.fullmatch(r"string(?:\[(\d+)\])?", t)
        if ms:
            n = int(ms.group(1)) if ms.group(1) else len(data) - pos
            chunk = data[pos:pos + n]
            pos += n
            out.append({"name": f["name"], "value": chunk.split(b"\x00")[0].decode("ascii", "replace").strip()})
            continue
        n = _size(t)
        if n is None or pos + n > len(data):
            out.append({"name": f["name"], "raw": data[pos:].hex(" ").upper(), "note": f"type {f['type']}"})
            break
        chunk = data[pos:pos + n]
        pos += n
        if t.startswith("data["):
            out.append({"name": f["name"], "raw": chunk.hex(" ").upper()})
            continue
        endian = "<" if f["order"].lower() == "low" or t == "intel float" else ">"
        raw_val = struct.unpack(endian + TYPE_FMT[t], chunk)[0]
        val = raw_val * f["mul"] / (f["div"] or 1.0) + f["add"]
        if float(val).is_integer():
            val = int(val)
        out.append({"name": f["name"], "value": val, "unit": f["unit"], "raw": chunk.hex(" ").upper()})
    if pos < len(data) and out and "raw" in out[-1] and "value" in out[-1]:
        out.append({"name": "(extra bytes)", "raw": data[pos:].hex(" ").upper()})
    return out


def main() -> int:
    p = argparse.ArgumentParser(description="List readable DIDs from a saved BMW SGBD doc.")
    p.add_argument("sgbd")
    p.add_argument("--json")
    a = p.parse_args()
    cat = load_catalog(a.sgbd)
    print(f"{cat['source']}: {cat['ecu']} - {len(cat['dids'])} readable DIDs")
    for e in cat["dids"]:
        types = ", ".join(f"{f['type']}{'[' + f['unit'] + ']' if f['unit'] not in ('-', '') else ''}" for f in e["fields"])
        print(f"  {e['did']:04X}  {e['name']:40s} {types}")
    if a.json:
        pathlib.Path(a.json).write_text(json.dumps(cat, indent=1), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
