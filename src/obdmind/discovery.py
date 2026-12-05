"""Scan a vehicle no profile describes yet: find its modules, read what they are and their trouble
codes, and write a capture file plus a draft profile. Script only (no AI needed); every request is
a read (TesterPresent 3E, reads 22 / 1A, code reads 19 / 18, generic OBD modes 01 02 03 05 06 07 09 0A).

    obdmind --link mx:auto scan

1. VIN (generic OBD mode 09) -> make (WMI table below) -> where to look.
2. TesterPresent to every address of the make's ranges, plus every address the make's generated
   (opendbc) profile knows. An adapter listens to one answer ID per request, so each range has an
   answer rule: tx+8 (ISO 15765-4), tx+0x400 (GM), tx-0x280 (Chrysler), 29-bit byte swap.
   Any answer, positive or negative, means a module is there.
3. Each module: identification (UDS 22 F1xx, KWP 1A 80, plus the make's opendbc identify reads),
   then trouble codes (UDS 19 02, else KWP 18 02).
4. Files: my-data/captures/<name>.json in the OBDMind folder (paths.captures_dir) (everything, VIN serial masked unless keep_vin) and
   ~/.obdmind/profiles/<make>/<id>.yaml (the draft profile; later runs pick it from the VIN).
"""

from __future__ import annotations

import datetime
import json
import re
import pathlib
import time
from dataclasses import dataclass
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from . import __version__, paths, profiles
from .errors import BusError, LinkError, NegativeResponse, NoResponse, ObdMindError
from . import codes as codesmod
from .features import read_module_dtcs
from .links.base import Address, Link
from .protocols import dtc as dtcmod
from .protocols import gmlan
from .protocols.obd2 import Obd2, is_can
from .safety import is_read_only

CAPTURE_FORMAT = "obdmind-capture/1"
SCAN_HEADER = "# DRAFT written by `obdmind scan`"

# First VIN characters -> make folder. Longest prefix wins. Not complete; extend freely.
WMI_MAKES: Dict[str, str] = {
    "1G": "gm", "2G": "gm", "3G": "gm", "KL": "gm", "1GT": "gm", "1GC": "gm", "1GY": "gm", "W0L": "gm",
    "1F": "ford", "2F": "ford", "3F": "ford", "1L": "ford", "5L": "ford", "WF0": "ford", "NM0": "ford",
    "1C": "chrysler", "2C": "chrysler", "3C": "chrysler", "1J": "chrysler", "1B": "chrysler", "1D": "chrysler",
    "2B": "chrysler", "2D": "chrysler", "3D": "chrysler", "ZAC": "chrysler",
    "JT": "toyota", "4T": "toyota", "5T": "toyota", "2T": "toyota",
    "JH": "honda", "1HG": "honda", "2HG": "honda", "5FN": "honda", "5J6": "honda", "5J8": "honda",
    "19X": "honda", "19U": "honda", "SHH": "honda", "SHS": "honda", "7FA": "honda",
    "KM": "hyundai", "KN": "hyundai", "5NP": "hyundai", "5NM": "hyundai", "5XY": "hyundai", "3KP": "hyundai",
    "KMU": "hyundai", "7YA": "hyundai",
    "JN": "nissan", "1N": "nissan", "3N": "nissan", "5N1": "nissan",
    "JF": "subaru", "4S": "subaru", "JM": "mazda", "3MZ": "mazda", "3MV": "mazda",
    "WVW": "volkswagen", "WVG": "volkswagen", "WV1": "volkswagen", "WV2": "volkswagen", "1VW": "volkswagen",
    "3VW": "volkswagen", "WAU": "volkswagen", "WA1": "volkswagen", "TRU": "volkswagen", "TMB": "volkswagen",
    "VSS": "volkswagen",
    "5YJ": "tesla", "7SA": "tesla", "LRW": "tesla", "XP7": "tesla", "7PD": "rivian",
    "VF3": "psa", "VF7": "psa", "VR3": "psa", "SAR": "mg", "LSJ": "mg",
    "WBA": "bmw", "WBS": "bmw", "WBY": "bmw", "WB1": "bmw", "5UX": "bmw", "5YM": "bmw", "4US": "bmw",
    "WDD": "mercedes", "WDB": "mercedes", "WDC": "mercedes", "W1K": "mercedes", "W1N": "mercedes", "4JG": "mercedes",
    "55S": "mercedes", "YV1": "volvo", "YV4": "volvo", "WP0": "porsche", "WP1": "porsche",
}

UDS_IDENT = [(0xF190, "VIN"), (0xF187, "part number"), (0xF18A, "supplier"), (0xF191, "hardware number"),
             (0xF189, "software version"), (0xF188, "software number"), (0xF195, "supplier software version"),
             (0xF197, "system name")]   # F18C (serial number) left out on purpose: it identifies one car
STANDARD_NAMES = {"can:7E0": "engine", "can:18DA10F1": "engine"}   # ISO 15765-4: first emissions ECU


@dataclass
class Range:
    """11-bit: tx first..last answering on tx + offset. 29-bit: target bytes first..last, sent as
    18DA<target>F1 and answered on 18DAF1<target>."""
    name: str
    first: int
    last: int
    offset: int = 8
    skip: Tuple[int, ...] = ()
    bits29: bool = False

    def addresses(self) -> Iterable[Address]:
        for n in range(self.first, self.last + 1):
            if n in self.skip:
                continue
            yield Address.can(0x18DA00F1 | (n << 8)) if self.bits29 else Address.can(n, n + self.offset)

    def __len__(self) -> int:
        return self.last - self.first + 1 - len([s for s in self.skip if self.first <= s <= self.last])


STANDARD = Range("11-bit 7xx (answer +8)", 0x700, 0x7F7, 8, tuple([0x7DF] + list(range(0x7E8, 0x7F0))))
BITS29 = Range("29-bit 18DAxxF1", 0x00, 0xFF, 0, (0xF1,), bits29=True)
# GMLAN diagnostic request IDs only (0x241-0x25F; 0x240 kept for gateways): the IDs above can carry
# normal traffic, where a probe frame could be taken for real data.
GM_USDT = Range("GM 24x-25x (answer +0x400)", 0x240, 0x25F, 0x400)
CHRYSLER = Range("Chrysler 7xx (answer -0x280)", 0x740, 0x7BF, -0x280)
VW = Range("VW group 7xx (answer +0x6A)", 0x700, 0x795, 0x6A, (0x7DF,))
BMW_SKIP = {0xDF, 0xEF, 0xF0, 0xF1, 0xF4}   # functional addresses and the tester itself
BITS29_MAKES = {"honda", "hyundai", "volkswagen", "psa", "mg", "tesla", "rivian"}


def make_from_vin(vin: Optional[str]) -> str:
    if not vin or len(vin) < 3:
        return "unknown"
    v = vin.upper()
    for n in (3, 2):
        if v[:n] in WMI_MAKES:
            return WMI_MAKES[v[:n]]
    return "unknown"


def plan_ranges(make: str, deep: bool = False, obd29: bool = False) -> List[Range]:
    """obd29: generic OBD-II answered on 29-bit identifiers, so the modules are likely there too."""
    ranges = [STANDARD]
    if make == "gm" or deep:
        ranges.append(GM_USDT)
    if make == "chrysler" or deep:
        ranges.append(CHRYSLER)
    if make == "volkswagen" or deep:
        ranges.append(VW)
    if make in BITS29_MAKES or make == "unknown" or deep or obd29:
        ranges.append(BITS29)
    return ranges


def _any_model(make: str) -> Optional[profiles.Profile]:
    return profiles.all_profiles().get(f"{make}-any-model-opendbc")


def _text(b: bytes) -> str:
    return "".join(chr(c) if 0x20 <= c <= 0x7E else "." for c in b).strip(". ")


def _show(b: bytes) -> Dict[str, str]:
    return {"hex": b.hex(" ").upper(), "text": _text(b)}


def mask_vin(vin: Optional[str]) -> Optional[str]:
    """Keep what describes the model (WMI, VDS, year, plant); hide the serial number."""
    if not vin or len(vin) != 17:
        return vin
    return vin[:11] + "******"


def probe(link: Link, addr: Address, timeout: float) -> Optional[str]:
    """'7E 00' or '7F 3E 11' etc. when something answers, None when nothing does."""
    try:
        ans = link.request(addr, bytes([0x3E, 0x00]), timeout)
    except NoResponse:
        return None
    except NegativeResponse as exc:  # links normally return 7F answers; be safe
        return f"7F 3E {exc.nrc:02X}"
    return ans.hex(" ").upper()


def _gmlan_ident(link: Link, addr: Address) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for i, name in gmlan.IDENT.items():
        try:
            ans = link.request(addr, bytes([0x1A, i]), 0.5)
        except LinkError:
            continue
        if ans[:2] == bytes([0x5A, i]):
            out[f"1A {i:02X} {name}"] = {"hex": ans[2:].hex(" ").upper(), "text": gmlan.part_number(ans[2:])}
        elif ans[:1] == bytes([0x7F]) and len(ans) >= 3 and ans[2] == 0x11:
            break
    return out


def _probe_by_read(link: Link, addr: Address) -> Optional[str]:
    """Second check for a module that answered on this car before: some (BMW KWP) ignore
    TesterPresent at times but answer an identification read."""
    for req in (bytes([0x1A, 0x80]), bytes([0x22, 0xF1, 0x87])):
        try:
            return link.request(addr, req, 1.0).hex(" ").upper()[:20] + " (to " + req.hex(" ").upper() + ")"
        except LinkError:
            continue
    return None


def module_identity(link: Link, addr: Address, extra: List[Dict[str, Any]],
                    make: str = "") -> Tuple[str, Dict[str, Any]]:
    """(protocol guess, identification reads). GM: GMLAN 1A first. Others: UDS 22, then KWP 1A 80,
    then the make's own reads from opendbc."""
    if make == "gm" and addr.scheme == "can" and not addr.bits29:
        ident = _gmlan_ident(link, addr)
        if ident:
            return "gmlan", ident
    ident = {}
    uds_ok = False
    for did, name in UDS_IDENT:
        req = bytes([0x22, did >> 8, did & 0xFF])
        try:
            ans = link.request(addr, req, 0.5)
        except LinkError:
            continue
        if ans[:1] == b"\x62" and ans[1:3] == req[1:3]:
            ident[f"22 {did:04X} {name}"] = _show(ans[3:])
            uds_ok = True
        elif ans[:1] == b"\x7f" and len(ans) >= 3 and ans[2] in (0x11, 0x12):
            break  # service not supported: not UDS
        elif ans[:1] == b"\x7f":
            uds_ok = True  # UDS service, this DID refused (0x31) or similar
    kwp_ok = False
    try:
        ans = link.request(addr, bytes([0x1A, 0x80]), 0.5)
        if ans[:2] == b"\x5a\x80":
            ident["1A 80 ident"] = _show(ans[2:])
            kwp_ok = True
    except LinkError:
        pass
    # the make's own identification reads (opendbc), read-only requests only
    done = set()
    for item in extra:
        for req_hex in item.get("requests") or []:
            req = bytes.fromhex(req_hex.replace(" ", ""))
            if not req or req[0] == 0x3E or not is_read_only(req) or req in done:
                continue
            if req[:1] == b"\x22" and int.from_bytes(req[1:3], "big") in [d for d, _ in UDS_IDENT]:
                continue
            done.add(req)
            try:
                ans = link.request(addr, req, 0.5)
            except LinkError:
                continue
            if ans[:1] == bytes([req[0] + 0x40]):
                ident[f"{req_hex} (opendbc)"] = _show(ans[len(req):])
    proto = "uds" if uds_ok else ("kwp" if kwp_ok else "auto")
    return proto, ident


OBD_INFO = [(0x04, "calibration id"), (0x06, "calibration verification number"), (0x0A, "ECU name")]


def code_details(link: Link, addr: Address, raw: str) -> Dict[str, Any]:
    """UDS snapshot (19 04) and extended data (19 06) for one code, all records (FF), kept as hex:
    their layout is the manufacturer's (e.g. mileage, date, occurrence counter)."""
    out: Dict[str, Any] = {}
    try:
        dtc = bytes.fromhex(raw)[:3]
    except ValueError:
        return out
    if len(dtc) != 3:
        return out
    for sub, key in ((0x04, "snapshot"), (0x06, "extended_data")):
        try:
            ans = link.request(addr, bytes([0x19, sub]) + dtc + bytes([0xFF]), 2.0)
        except LinkError as exc:
            out[key] = {"error": str(exc)}
            continue
        if ans[:2] == bytes([0x59, sub]):
            out[key] = ans[2:].hex(" ").upper()
        elif ans[:1] == bytes([0x7F]) and len(ans) >= 3:
            out[key] = {"error": f"NRC 0x{ans[2]:02X}"}
    return out


def _mark_duplicates(mods: List[Dict[str, Any]]) -> None:
    """One module reached at two addresses (e.g. VW ABS at 7E4 and 713) has identical identification."""
    seen: Dict[str, str] = {}
    for m in mods:
        items = sorted((k, v.get("hex")) for k, v in m.get("ident", {}).items() if "VIN" not in k)
        if not items:
            continue          # nothing but the VIN, which every module of the car shares: no evidence
        sig = repr(items)
        if sig in seen:
            m["same_as"] = seen[sig]
        else:
            seen.setdefault(sig, m["address"])


def _valid_vin(v: str) -> bool:
    return len(v) == 17 and v.isalnum() and v.isascii() and not set(v.upper()) & set("IOQ")


def _vin_from_modules(mods: List[Dict[str, Any]]) -> Optional[str]:
    for m in mods:
        for key, val in (m.get("ident") or {}).items():
            text = str((val or {}).get("text") or "").strip()
            if "VIN" in key and _valid_vin(text):
                return text.upper()
    return None


def _set_vehicle(cap: Dict[str, Any], vin: Optional[str], make: str, say: Callable[[str], None],
                 source: str = "") -> Dict[str, Any]:
    """Fill cap["vehicle"] from the VIN (decoded offline, plus vPIC when online). Returns the decode."""
    old = cap.get("vehicle") or {}
    cap["vehicle"] = {"vin": vin, "wmi": vin[:3] if vin else None, "make": make,
                      "model_year_code": vin[9] if vin and len(vin) == 17 else None}
    if "profiles" in old:
        cap["vehicle"]["profiles"] = old["profiles"]
    if source:
        cap["vehicle"]["vin_source"] = source
    decoded: Dict[str, Any] = {}
    if vin:
        from . import vin as vinmod

        decoded = vinmod.decode(vin)
        for k, val in decoded.items():
            if k not in ("vin", "wmi", "make", "source") and val not in (None, ""):
                cap["vehicle"][k] = val
        cap["vehicle"]["decoded_by"] = decoded.get("source")
        cap["vehicle"]["description"] = vinmod.describe(decoded)
        say(f"vehicle: {cap['vehicle']['description']}")
    return decoded


def scan_vehicle(link: Link, make: Optional[str] = None, deep: bool = False, timeout: float = 0.15,
                 read_codes: bool = True, progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Read-only scan. Returns the capture (dict); see write_files() to store it."""
    say = progress or (lambda s: None)
    t0 = time.time()
    cap: Dict[str, Any] = {"format": CAPTURE_FORMAT, "tool": f"obdmind {__version__}",
                           "time": datetime.datetime.now().isoformat(timespec="seconds"), "link": link.name,
                           "adapter": link.adapter, "battery_v": link.battery_voltage()}
    vin = None
    generic: Dict[str, Any] = {}
    if "obd" in link.schemes:
        try:  # fail early and loudly when the adapter itself has a problem
            link.request_all(Address.obd(), bytes([0x01, 0x00]), 1.0)
        except NoResponse:
            say("generic OBD-II: no answer (ignition off, or not an OBD-II vehicle?)")
        say("generic OBD-II: VIN, supported data, MIL, codes, freeze frame, readiness, test results")
        obd = Obd2(link)
        vin = obd.vin()
        for key, fn in (("supported_pids", obd.supported_pids), ("mil", obd.mil_status)):
            try:
                val = fn()
                generic[key] = ({k: [f"{p:02X}" for p in v] for k, v in val.items()}
                                if key == "supported_pids" else val)
            except ObdMindError as exc:
                generic[key] = {"error": str(exc)}
        if read_codes:
            try:
                found = obd.read_dtcs()
                codesmod.annotate(found, make_from_vin(vin) if vin else (make or ""))
                generic["dtcs"] = [d.to_dict() for d in found]
            except ObdMindError as exc:
                generic["dtcs_error"] = str(exc)
            try:
                generic["freeze_frames"] = obd.freeze_frames()
            except ObdMindError as exc:
                generic["freeze_frames_error"] = str(exc)
            generic["obd_data"] = obd.report_data(is_can(link))
        for pid, name in OBD_INFO:   # mode 09 identification (calibration ids etc.)
            try:
                answers = link.request_all(Address.obd(), bytes([0x09, pid]), 1.0)
            except LinkError:
                continue
            generic.setdefault("info", {})[f"09 {pid:02X} {name}"] = {
                k: _show(v[3:] if len(v) > 3 else v) for k, v in answers.items() if v[:1] == bytes([0x49])}
    bus = getattr(link, "bus", None)
    cap["bus"] = bus
    if bus:
        say(f"vehicle bus: {bus['name']}")
    obd29 = (any(k.startswith("can:18") for k in generic.get("supported_pids") or {})
             or bool(bus and bus.get("protocol") in ("7", "9")))
    if obd29:
        generic["can_ids"] = "29-bit"
    make = make or make_from_vin(vin)
    decoded = _set_vehicle(cap, vin, make, say)
    cap["generic"] = generic

    # where to look
    anym = _any_model(make)
    known: Dict[str, Tuple[Address, str]] = {}
    for_vin = profiles.for_vin(vin, decoded) if vin else []
    families = [p for p in for_vin if p.raw.get("family")]       # shared profiles (recipes only)
    curated = [p for p in for_vin if "-scan-" not in p.id and not p.raw.get("family")]
    seen_before = set()   # modules that answered on this car before (curated or earlier scan)
    for prof in (([anym] if anym else []) + [p for p in for_vin if "-scan-" in p.id]
                 + families + curated):                                  # curated names win
        for m in prof.modules:
            if m.address.scheme == "can":
                known[m.address.key()] = (m.address, m.name)
                if prof in for_vin:
                    seen_before.add(m.address.key())
    cap["vehicle"]["profiles"] = [p.id for p in curated]
    family = profiles.most_specific(families)
    if len(family) == 1:
        cap["vehicle"]["family"] = family[0].id     # the draft profile extends it (inherits recipes)
    ranges = plan_ranges(make, deep, obd29)
    for prof in [anym] + for_vin if anym else for_vin:   # BMW logical addresses known for this car
        for m in prof.modules:
            if m.address.scheme == "bmw":
                known[m.address.key()] = (m.address, m.name)
                if prof in for_vin:
                    seen_before.add(m.address.key())
    addrs: List[Address] = [a for a, _ in known.values()]
    seen = set(known)
    for r in ranges:
        for a in r.addresses():
            if a.key() not in seen:
                seen.add(a.key())
                addrs.append(a)
    if make == "bmw" and "bmw" in link.schemes:   # BMW: target byte on 0x6F1, answers on 0x600 + address
        for n in range(0x00, 0x100):
            a = Address.bmw(n)
            if n not in BMW_SKIP and a.key() not in seen:
                seen.add(a.key())
                addrs.append(a)
    if bus and not bus.get("can500"):
        # Older buses (J1850, K-line) and CAN 250 kbps: generic OBD-II only. Probing addresses
        # meant for CAN 500 kbps would be pointless there, or put frames on a bus at a wrong speed.
        addrs = []
        cap["probe"] = {"request": "3E 00", "addresses_tried": 0, "ranges": [],
                        "skipped": f"no module search on {bus['name']}: engine and emissions codes only"}
        say(f"{bus['name']}: engine and emissions codes only (no module search on this bus)")
    else:
        cap["probe"] = {"request": "3E 00", "timeout_s": timeout, "known_addresses": len(known),
                        "ranges": [r.name for r in ranges], "addresses_tried": len(addrs)}
    if addrs:
        say(f"probing {len(addrs)} addresses ({', '.join(r.name for r in ranges)}"
            f"{f', plus {len(known)} known from {anym.id}' if anym else ''})")

    found: List[Tuple[Address, str]] = []
    errors = 0
    for i, a in enumerate(addrs, 1):
        if a.scheme not in link.schemes:
            continue
        try:
            # a module seen on this car before gets a long timeout and a second try: slow or
            # just waking up (an Audi's rear door modules missed the 0.15 s probe once)
            ans = probe(link, a, max(timeout, 1.0) if a.key() in seen_before else timeout)
            if ans is None and a.key() in seen_before:
                ans = probe(link, a, 1.0) or _probe_by_read(link, a)
                if ans is None:
                    cap.setdefault("missing_since_last_time", []).append(a.key())
            errors = 0
        except BusError as exc:    # errors on the vehicle bus: send nothing more
            cap["probe"]["stopped"] = str(exc)
            say(f"scan stopped: the adapter reported errors on the vehicle bus ({exc}); nothing more is sent")
            found = []
            break
        except LinkError as exc:   # adapter trouble, not "nobody there"
            errors += 1
            cap.setdefault("probe_errors", []).append(f"{a.key()}: {exc}")
            if errors >= 5:
                raise LinkError(f"scan stopped, the adapter keeps failing: {exc}") from exc
            continue
        if ans is not None:
            found.append((a, ans))
            say(f"  found {a.key()} ({ans})")
        if i % 64 == 0:
            say(f"  ... {i}/{len(addrs)}")
    extra = anym.raw.get("identify", []) if anym else []

    mods = []
    for a, ans in found:
        name = (known.get(a.key(), (None, None))[1] or STANDARD_NAMES.get(a.key())
                or f"module-{a.key()[4:].replace('/', '-').replace('.', '-').lower()}")
        say(f"reading {name} ({a.key()})")
        proto, ident = module_identity(link, a, extra, make)
        entry: Dict[str, Any] = {"name": name, "address": a.key(), "tester_present": ans,
                                 "protocol": proto, "ident": ident}
        if read_codes:
            try:
                codes, used = read_module_dtcs(link, a, "auto" if proto == "auto" else proto)
                for d in codes:
                    d.module = name
                codesmod.annotate(codes, make)
                entry["dtcs"] = [d.to_dict() for d in codes]
                entry["protocol"] = used
                if used == "uds":
                    for d in entry["dtcs"]:
                        d.update(code_details(link, a, d["raw"]))
            except NegativeResponse as exc:
                entry["dtc_error"] = f"NRC 0x{exc.nrc:02X} {exc.name}"
                if exc.nrc == 0x11:
                    entry["dtc_error"] = "code reads not supported (tried UDS 19, KWP 18, GMLAN A9)"
            except BusError as exc:            # errors on the vehicle bus: send nothing more
                entry["dtc_error"] = str(exc)
                mods.append(entry)
                cap.setdefault("probe", {})["stopped"] = str(exc)
                say(f"stopped: the adapter reported errors on the vehicle bus ({exc}); nothing more is sent")
                break
            except ObdMindError as exc:
                entry["dtc_error"] = str(exc)
        mods.append(entry)
    _mark_duplicates(mods)
    cap["modules"] = mods
    if not vin:   # generic OBD-II gave none: a module's own VIN (UDS F190) will do
        vin = _vin_from_modules(mods)
        if vin:
            say(f"VIN read from a module ({vin[:11]}...)")
            _set_vehicle(cap, vin, make if make != "unknown" else make_from_vin(vin), say,
                         source="module (UDS F190)")
    cap["total_dtcs"] = len(generic.get("dtcs") or []) + sum(len(m.get("dtcs") or []) for m in mods)
    cap["duration_s"] = round(time.time() - t0, 1)
    return cap


# ---------------------------------------------------------------------------------------------
# Files
# ---------------------------------------------------------------------------------------------
def _hide_vin_everywhere(cap: Dict[str, Any], vin: str) -> None:
    masked = mask_vin(vin) or ""
    cap["vehicle"]["vin"] = masked
    for m in cap.get("modules", []):
        for key, val in list(m.get("ident", {}).items()):
            if vin and vin in val.get("text", ""):
                m["ident"][key] = {"hex": "(hidden: contains the VIN)", "text": val["text"].replace(vin, masked)}


def draft_profile(cap: Dict[str, Any]) -> Dict[str, Any]:
    v = cap["vehicle"]
    vin = v.get("vin") or ""
    make = v.get("make") or "unknown"
    tag = (vin[:8] + vin[9:11]).lower() if len(vin) == 17 else datetime.date.today().strftime("%Y%m%d")
    pid = f"{make}-scan-{tag}"
    desc = v.get("description") if v.get("model") else ""
    prof: Dict[str, Any] = {
        "id": pid,
        "name": (f"{desc} (scanned {cap['time'][:10]})" if desc else
                 f"{make.upper() if len(make) <= 3 else make.title()} vehicle {vin[:11] or ''} (scanned {cap['time'][:10]})".replace("  ", " ")),
        "make": make,
        "verified": False,
        "links": [{"sim": "sim", "hsfz": "enet", "doip": "enet"}.get(cap.get("link", ""), "mx")],
        "notes": (f"Draft from obdmind scan on {cap['time']}: modules that answered TesterPresent, with the "
                  "protocol that answered. Add a model name, check it, then share the capture file."),
    }
    if v.get("family"):
        prof["extends"] = v["family"]
    if len(vin) >= 3:
        prof["match"] = {"wmi": [vin[:3]]}
    if len(vin) == 17:
        # same model, body and engine (positions 4-8) and model year (10), any serial
        prof["match"]["vin"] = "^" + vin[:8] + "." + vin[9]
    if v.get("model"):
        prof["match"]["model"] = "^" + re.escape(str(v["model"])) + "$"
    mods = []
    for m in cap.get("modules", []):
        if m.get("same_as"):
            continue   # listed once, under its first address
        mod: Dict[str, Any] = {"name": m["name"], "address": m["address"], "protocol": m.get("protocol", "auto"),
                               "verified": True, "seen_by": "capture"}
        sw = [val["text"] for k, val in m.get("ident", {}).items()
              if ("software" in k or "1A 80" in k or "opendbc" in k) and val.get("text")]
        if sw:
            mod["fw_versions"] = sw[:4]
        mods.append(mod)
    prof["modules"] = mods
    return prof


def write_files(cap: Dict[str, Any], keep_vin: bool = False, profile: bool = True) -> Dict[str, str]:
    """Write the capture and (unless profile=False) the draft profile. Returns their paths."""
    out: Dict[str, str] = {}
    vin = cap["vehicle"].get("vin") or ""
    prof = draft_profile(cap)                       # built from the full VIN (only its model part is used)
    if not keep_vin and vin:
        _hide_vin_everywhere(cap, vin)
    cdir = paths.captures_dir()
    cdir.mkdir(parents=True, exist_ok=True)
    cpath = cdir / f"{prof['id']}-{cap['time'].replace(':', '').replace('-', '')}.json"
    cpath.write_text(json.dumps(cap, indent=2, ensure_ascii=False), encoding="utf-8")
    out["capture"] = str(cpath)
    existing = cap["vehicle"].get("profiles") or []
    if profile and vin and not re.match(r"^[A-HJ-NPR-Z0-9]{3}", vin.upper()):
        out["profile_skipped"] = "not a real VIN (e.g. the demo car): no draft profile written"
    elif profile and prof["modules"] and existing:
        out["profile_existing"] = f"{', '.join(existing)} (a shipped profile covers this VIN; no draft written)"
    elif profile and prof["modules"]:
        import yaml

        pdir = paths.home() / "profiles" / prof["make"]
        pdir.mkdir(parents=True, exist_ok=True)
        ppath = pdir / f"{prof['id']}.yaml"
        if ppath.exists() and not ppath.read_text(encoding="utf-8").startswith(SCAN_HEADER):
            out["profile_kept"] = f"{ppath} (edited by hand; not overwritten)"
        else:
            text = (f"{SCAN_HEADER} on {cap['time']}; rewritten by the next scan until you edit this line.\n"
                    "# yaml-language-server: $schema=https://raw.githubusercontent.com/OBDMind/OBDMind/main/profiles/schema.json\n"
                    + yaml.safe_dump(prof, sort_keys=False, allow_unicode=True, width=110))
            ppath.write_text(text, encoding="utf-8")
            out["profile"] = str(ppath)
    return out


def summary_lines(cap: Dict[str, Any]) -> List[str]:
    v = cap["vehicle"]
    lines = [f"Vehicle: {v.get('vin') or 'VIN not read'}  make: {v.get('make')}  ({cap['duration_s']} s)"]
    if v.get("description"):
        lines.append(f"  {v['description']}")
    g = cap.get("generic", {})
    for ecu, st in (g.get("mil") or {}).items():
        if isinstance(st, dict) and "mil_on" in st:
            lines.append(f"  {ecu}: MIL {'ON' if st['mil_on'] else 'off'}, {st['dtc_count']} emissions code(s)")
    for d in g.get("dtcs") or []:
        lines.append(f"  generic {d.get('module')}: {d.get('code')} ({d.get('source')}) {d.get('description', '')}".rstrip())
    if cap.get("bus"):
        lines.append(f"  bus: {cap['bus'].get('name')}")
    probe = cap.get("probe") or {}
    if probe.get("skipped") or probe.get("stopped"):
        lines.append(f"Module search: {probe.get('skipped') or 'stopped: ' + probe['stopped']}")
    lines.append(f"Modules found: {len(cap['modules'])} of {probe.get('addresses_tried', 0)} addresses tried")
    for m in cap["modules"]:
        ident = next((x["text"] for k, x in m["ident"].items() if x.get("text") and "VIN" not in k), "")
        codes = m.get("dtcs")
        cs = (", ".join(d.get("code", "?") for d in codes) or "no codes") if codes is not None else m.get("dtc_error", "")
        same = f"  (same module as {m['same_as']})" if m.get("same_as") else ""
        lines.append(f"  {m['address']:14s} {m['name']:24s} {m['protocol']:4s}  {cs}   {ident[:40]}{same}")
    if cap.get("missing_since_last_time"):
        lines.append(f"Did not answer this time (seen before): {', '.join(cap['missing_since_last_time'])}")
    lines.append(f"Trouble codes in total: {cap['total_dtcs']}")
    return lines
