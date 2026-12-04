"""Trouble-code meaning: what a code's structure says, its status in plain words, and its text.

Three layers:
1. explain(): the structure of any SAE-format code (system, generic or manufacturer range,
   subsystem, failure type) and its status bits in words. Needs no data.
2. Generic texts: profiles/generic/codes.yaml (CC0), for codes in the SAE-defined ranges only.
3. Per-make texts: profiles/<make>/codes.yaml (CC0), then the user's private manufacturer tables
   (<data>/<make>/dtc/*.json), then the user's own notes (~/.obdmind/profiles/<make>/codes.yaml).
   Later layers win. Entries may be limited to one module (manufacturer numbers repeat across
   modules: BMW 3429 means different things in different control units).
"""

from __future__ import annotations

import json
import pathlib
import re
from typing import Any, Dict, Iterable, List, Optional, Tuple

import yaml

from . import paths
from .protocols.dtc import Dtc

SYSTEMS = {"P": "powertrain", "C": "chassis", "B": "body", "U": "network"}

# SAE J2012 subsystem groups of generic powertrain codes, by the first two digits.
P_GROUPS = {
    "P00": "fuel and air metering, auxiliary emission controls",
    "P01": "fuel and air metering",
    "P02": "fuel and air metering (injector circuits)",
    "P03": "ignition system or misfire",
    "P04": "auxiliary emission controls",
    "P05": "vehicle speed, idle control and auxiliary inputs",
    "P06": "control module and output circuits",
    "P07": "transmission", "P08": "transmission", "P09": "transmission",
    "P0A": "hybrid / electric propulsion",
    "P20": "fuel and air metering, auxiliary emission controls",
    "P21": "fuel and air metering, auxiliary emission controls",
    "P22": "fuel and air metering, auxiliary emission controls",
    "P23": "ignition system or misfire",
    "P24": "auxiliary emission controls",
    "P25": "auxiliary inputs",
    "P26": "control module and output circuits",
    "P27": "transmission",
    "P2A": "fuel and air metering",
    "P34": "cylinder deactivation",
}
U_GROUPS = {"U00": "network electrical", "U01": "lost communication", "U02": "lost communication",
            "U03": "network software / configuration", "U04": "invalid data received"}

# Failure type byte (the third byte of UDS and GMLAN codes): SAE J2012 / ISO 15031-6 categories,
# in our own words.
FAILURE_TYPES = {
    0x00: "no further detail",
    0x01: "general electrical failure", 0x02: "general signal failure", 0x03: "frequency / PWM failure",
    0x04: "internal failure", 0x05: "programming failure", 0x06: "logic (algorithm) failure",
    0x07: "mechanical failure", 0x08: "bus signal or message failure", 0x09: "component failure",
    0x11: "circuit short to ground", 0x12: "circuit short to battery", 0x13: "circuit open",
    0x14: "circuit short to ground or open", 0x15: "circuit short to battery or open",
    0x16: "circuit voltage below threshold", 0x17: "circuit voltage above threshold",
    0x18: "circuit current below threshold", 0x19: "circuit current above threshold",
    0x1A: "circuit resistance below threshold", 0x1B: "circuit resistance above threshold",
    0x1C: "circuit voltage out of range", 0x1D: "circuit current out of range",
    0x1E: "circuit resistance out of range", 0x1F: "circuit intermittent",
    0x21: "signal amplitude below minimum", 0x22: "signal amplitude above maximum",
    0x23: "signal stuck low", 0x24: "signal stuck high", 0x25: "signal shape / waveform wrong",
    0x26: "signal changes too slowly", 0x27: "signal changes too fast",
    0x28: "signal bias out of range / zero adjustment failed", 0x29: "signal invalid",
    0x2F: "signal erratic",
    0x31: "no signal", 0x32: "signal low time too short", 0x33: "signal low time too long",
    0x34: "signal high time too short", 0x35: "signal high time too long",
    0x36: "signal frequency too low", 0x37: "signal frequency too high",
    0x38: "signal frequency incorrect", 0x39: "too few pulses", 0x3A: "too many pulses",
    0x41: "checksum failure", 0x42: "memory failure", 0x43: "special memory failure",
    0x44: "data memory failure", 0x45: "program memory failure",
    0x46: "calibration / parameter memory failure", 0x47: "watchdog / safety processor failure",
    0x48: "supervision software failure", 0x49: "internal electronic failure",
    0x4A: "incorrect component installed", 0x4B: "over temperature",
    0x51: "not programmed", 0x52: "not activated", 0x53: "deactivated",
    0x54: "calibration missing", 0x55: "not configured",
    0x61: "signal calculation failure", 0x62: "signals disagree", 0x63: "protection time-out",
    0x64: "signal not plausible", 0x65: "too few transitions / events",
    0x66: "too many transitions / events", 0x67: "signal incorrect after event",
    0x68: "event information",
    0x71: "actuator stuck", 0x72: "actuator stuck open", 0x73: "actuator stuck closed",
    0x74: "actuator slipping", 0x75: "emergency position not reachable",
    0x76: "wrong mounting position", 0x77: "commanded position not reachable",
    0x78: "alignment or adjustment incorrect", 0x79: "mechanical linkage failure",
    0x7A: "fluid leak or seal failure", 0x7B: "fluid level low",
    0x81: "invalid serial data received", 0x82: "message counter wrong or not updated",
    0x83: "message protection value wrong", 0x84: "signal below allowed range",
    0x85: "signal above allowed range", 0x86: "signal invalid", 0x87: "message missing",
    0x88: "bus off",
    0x91: "parameter out of limits", 0x92: "performance or incorrect operation",
    0x93: "no operation", 0x94: "unexpected operation", 0x95: "incorrect assembly",
    0x96: "component internal failure", 0x97: "operation obstructed or blocked",
    0x98: "component or system over temperature",
}

_SAE = re.compile(r"^([PCBU])([0-3])([0-9A-F])([0-9A-F]{2})(?:-([0-9A-F]{2}))?$")


def _range_kind(letter: str, d1: str, d2: str) -> str:
    """'generic' (SAE-defined meaning), 'manufacturer', or 'reserved' for a code's range."""
    if letter == "P":
        if d1 in "02":
            return "generic"
        if d1 == "1":
            return "manufacturer"
        return "generic" if d2 in "456789" else "manufacturer"      # P34xx-P39xx SAE, P30-P33 maker
    if d1 == "0":
        return "generic"
    if d1 in "12":
        return "manufacturer"
    return "reserved"


def parse(code: str) -> Optional[Dict[str, str]]:
    m = _SAE.match((code or "").strip().upper())
    if not m:
        return None
    letter, d1, d2, rest, ft = m.groups()
    return {"base": f"{letter}{d1}{d2}{rest}", "letter": letter, "d1": d1, "d2": d2, "ft": ft or ""}


def explain(code: str, source: str = "") -> Dict[str, Any]:
    """What the code's form says, without any table."""
    p = parse(code)
    if not p or source.startswith("kwp"):
        return {"form": "manufacturer number",
                "category": "manufacturer-specific code: its meaning is in the manufacturer's tables"}
    if p["base"][1:] == "0000":
        out0: Dict[str, Any] = {"form": "manufacturer number", "system": SYSTEMS[p["letter"]],
                                "category": "not a standard code (0000): the manufacturer's own number, "
                                            "often an internal module fault"}
        if p["ft"]:
            ft = int(p["ft"], 16)
            out0["failure_type"] = FAILURE_TYPES.get(ft, f"failure type 0x{ft:02X} (manufacturer-specific)")
        return out0
    kind = _range_kind(p["letter"], p["d1"], p["d2"])
    out: Dict[str, Any] = {"form": "SAE", "system": SYSTEMS[p["letter"]], "range": kind}
    group = (P_GROUPS if p["letter"] == "P" else U_GROUPS if p["letter"] == "U" else {}).get(p["base"][:3])
    if group and kind == "generic":
        out["subsystem"] = group
    words = {"generic": "standard code (same meaning on every vehicle)",
             "manufacturer": "manufacturer-specific code",
             "reserved": "range reserved by SAE (some manufacturers use it for their own codes)"}[kind]
    out["category"] = f"{SYSTEMS[p['letter']]}, {words}" + (f", {group}" if "subsystem" in out else "")
    if p["ft"]:
        ft = int(p["ft"], 16)
        out["failure_type"] = FAILURE_TYPES.get(ft, f"failure type 0x{ft:02X} (manufacturer-specific)")
    return out


def state(d: Dtc) -> str:
    """The status byte in plain words."""
    src, st = d.source or "", d.status
    if src.startswith("obd mode"):
        return {"03": "confirmed (emissions)", "07": "pending: seen once, not confirmed yet",
                "0A": "permanent: clears itself only after the fault is fixed and the car is driven"}.get(
                    src[-2:].upper(), "")
    if st is None:
        return ""
    if src.startswith("uds"):
        parts = []
        if st & 0x01:
            parts.append("active now")
        if st & 0x08:
            parts.append("confirmed")
        elif st & 0x04:
            parts.append("pending: seen once, not confirmed yet")
        if not st & 0x01 and st & 0x20:
            parts.append("failed since the codes were last cleared, not active now")
        if st & 0x80:
            parts.append("warning light requested")
        return ", ".join(parts) or "no fault bits set"
    if src.startswith("kwp"):
        # ISO 14230 storage state (bits 6-5) and warning lamp (bit 7); manufacturers may differ.
        stored = {0: "", 1: "stored, not present now", 2: "intermittent (maturing)", 3: "present now"}[(st >> 5) & 3]
        return ", ".join(x for x in (stored, "warning light on" if st & 0x80 else "") if x)
    return ""


# ---------------------------------------------------------------------------------------------
# Tables
# ---------------------------------------------------------------------------------------------
Entry = Dict[str, Any]   # {"text", "module"?, "source", "verified"?, "layer"}


def _norm(code: str) -> str:
    return code.strip().upper()


def _load_yaml(path: pathlib.Path, layer: str) -> List[Tuple[str, Entry]]:
    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except (OSError, yaml.YAMLError):
        return []
    out = []
    for e in doc.get("codes") or []:
        if isinstance(e, dict) and e.get("code") and e.get("text"):
            out.append((_norm(str(e["code"])), {**e, "layer": layer}))
    return out


def _private_json(make: str) -> List[Tuple[str, Entry]]:
    out = []
    for p in paths.find_data(make, "dtc", "*.json"):
        try:
            doc = json.loads(p.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        for val in doc.values():
            if isinstance(val, dict) and all(isinstance(v, str) for v in val.values()):
                out += [(_norm(k), {"text": v, "layer": "private", "source": p.name})
                        for k, v in val.items() if len(k) >= 4]
    return out


def table_files(make: str) -> List[Tuple[pathlib.Path, str]]:
    """(file, layer) in increasing priority."""
    files: List[Tuple[pathlib.Path, str]] = []
    user = paths.home() / "profiles"
    for d in reversed(paths.profile_dirs()):        # profile_dirs() lists the highest priority first
        for name in ("generic", make):
            f = d / name / "codes.yaml"
            if f.is_file() and (f, "") not in files:
                files.append((f, "user" if user in f.parents else ("generic" if name == "generic" else "make")))
    return files


class CodeTable:
    def __init__(self, make: str = "") -> None:
        self.make = (make or "").lower()
        self.generic: Dict[str, Entry] = {}
        self.entries: Dict[str, List[Entry]] = {}
        files = table_files(self.make) if self.make else table_files("generic")
        for f, layer in files:
            for code, e in _load_yaml(f, layer):
                if layer == "generic":
                    self.generic[code] = e
                else:
                    self.entries.setdefault(code, []).append(e)
        if self.make:
            for code, e in _private_json(self.make):
                self.entries.setdefault(code, []).append(e)
        order = {"make": 0, "private": 1, "user": 2}
        for lst in self.entries.values():
            lst.sort(key=lambda e: order.get(e["layer"], 0))   # last = highest priority

    def lookup(self, code: str, raw: str = "", module: str = "", source: str = "") -> Optional[Entry]:
        keys = [k for k in (_norm(code), _norm(raw), _norm(raw)[:4], _norm(code).split("-")[0]) if k]
        for k in keys:                                       # make, private, user: module match first
            cands = self.entries.get(k) or []
            hit = ([e for e in cands if e.get("module") and e["module"] == module]
                   or [e for e in cands if not e.get("module")])
            if hit:
                return hit[-1]
        p = parse(code)
        if (p and not source.startswith("kwp") and p["base"][1:] != "0000"
                and _range_kind(p["letter"], p["d1"], p["d2"]) == "generic"):
            return self.generic.get(code.upper()) or self.generic.get(p["base"])
        return None


_TABLES: Dict[str, CodeTable] = {}


def table(make: str = "") -> CodeTable:
    if make not in _TABLES:
        _TABLES[make] = CodeTable(make)
    return _TABLES[make]


def reload() -> None:
    _TABLES.clear()


def annotate(dtcs: Iterable[Dtc], make: str = "") -> None:
    """Fill description, its source, category, failure type and state in place."""
    t = table(make)
    for d in dtcs:
        info = explain(d.code, d.source)
        d.category = info.get("category", "")
        d.failure_type = info.get("failure_type", "")
        d.state = state(d)
        e = t.lookup(d.code, d.raw, d.module, d.source)
        if e:
            d.description = e["text"]
            d.description_source = {"generic": "generic table", "make": f"{make} table",
                                    "private": "your private data", "user": "your notes"}[e["layer"]]
            if e.get("verified") is False and e["layer"] in ("make", "generic"):
                d.description_source += " (unconfirmed)"


def add_user_code(make: str, code: str, text: str, module: str = "", note: str = "") -> pathlib.Path:
    """Add or replace an entry in ~/.obdmind/profiles/<make>/codes.yaml (your own notes)."""
    f = paths.home() / "profiles" / make.lower() / "codes.yaml"
    f.parent.mkdir(parents=True, exist_ok=True)
    doc: Dict[str, Any] = {}
    if f.is_file():
        doc = yaml.safe_load(f.read_text(encoding="utf-8")) or {}
    doc.setdefault("make", make.lower())
    codes = [e for e in doc.get("codes") or []
             if not (_norm(str(e.get("code", ""))) == _norm(code) and (e.get("module") or "") == module)]
    entry: Dict[str, Any] = {"code": _norm(code), "text": text}
    if module:
        entry["module"] = module
    entry["source"] = "observed"
    if note:
        entry["note"] = note
    entry["verified"] = False
    codes.append(entry)
    doc["codes"] = sorted(codes, key=lambda e: (_norm(str(e["code"])), e.get("module") or ""))
    header = "# yaml-language-server: $schema=https://raw.githubusercontent.com/OBDMind/OBDMind/master/profiles/codes.schema.json\n"
    f.write_text(header + yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=110), encoding="utf-8")
    reload()
    return f
