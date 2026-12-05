"""High-level features built on links, protocols and profiles. All of them only read, except
plan_service_reset / plan_clear_dtcs, which return a Plan for a person to approve."""

from __future__ import annotations

import datetime
import json
from typing import Any, Callable, Dict, List, Optional, Tuple

from . import codec, profiles, units
from . import codes as codesmod
from .errors import LinkError, NegativeResponse, NoResponse, ObdMindError, ProfileError
from .links.base import Address, Link
from .plans import Plan, Step
from .profiles import Module, Profile
from .protocols import dtc as dtcmod
from .protocols.obd2 import Obd2, is_can
from .protocols.gmlan import Gmlan
from .protocols.uds import Kwp, Uds, check

IDENT_DIDS = [(0xF190, "VIN"), (0xF150, "BMW SGBD index"), (0xF187, "spare part number"),
              (0xF18A, "supplier"), (0xF18C, "serial number"), (0xF189, "software version"),
              (0xF197, "system name")]


def _show(b: bytes) -> str:
    text = "".join(chr(c) if 0x20 <= c <= 0x7E else "." for c in b)
    return f"{b.hex(' ').upper()}  |{text}|"


# ---------------------------------------------------------------------------------------------
# Identify
# ---------------------------------------------------------------------------------------------
def identify(link: Link, profile: Optional[Profile] = None, online: Optional[bool] = None) -> Dict[str, Any]:
    """VIN from generic OBD (mode 09) or, failing that, UDS F190 on the profile's modules; then
    decoded (obdmind.vin: offline, plus NHTSA vPIC unless online is False / OBDMIND_OFFLINE)."""
    out: Dict[str, Any] = {"link": link.name}
    vin = None
    if "obd" in link.schemes:
        vin = Obd2(link).vin()
        out["vin_source"] = "obd mode 09" if vin else None
    if not vin and profile:
        for m in profile.modules:
            if m.protocol != "uds" or m.address.scheme not in link.schemes:
                continue
            try:
                vin = Uds(link, m.address).read_did(0xF190).decode("ascii", "replace").strip()
                out["vin_source"] = f"{m.name} DID F190"
                break
            except ObdMindError:
                continue
    if not vin and getattr(link, "announced_vin", None):
        vin = link.announced_vin
        out["vin_source"] = "announced by the vehicle (ENET)"
    out["vin"] = vin
    bus = getattr(link, "bus", None)
    if bus:
        out["bus"] = bus["name"]
    if vin:
        from . import profiles
        from . import vin as vinmod

        vehicle = vinmod.decode(vin, online)
        vehicle.pop("vin", None)
        out["vehicle"] = vehicle
        out["description"] = vinmod.describe(vehicle)
        out["matching_profiles"] = [p.id for p in profiles.for_vin(vin, vehicle)]
    return out


# ---------------------------------------------------------------------------------------------
# Modules
# ---------------------------------------------------------------------------------------------
def discover_modules(link: Link, scheme: str = "bmw", first: int = 0x00, last: int = 0xFF,
                     skip: Optional[List[int]] = None, timeout: float = 0.4) -> List[int]:
    """Find modules by sending TesterPresent (3E 00) to every address in a range."""
    skip_set = set(skip or [0xDF, 0xEF, 0xF0, 0xF1, 0xF4])
    found = []
    for a in range(first, last + 1):
        if a in skip_set:
            continue
        addr = Address.bmw(a) if scheme == "bmw" else Address.can(a)
        try:
            link.request(addr, bytes([0x3E, 0x00]), timeout)
        except NoResponse:
            continue
        found.append(a)
    return found


def module_ident(link: Link, module: Module) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    if module.protocol == "gmlan":
        return Gmlan(link, module.address).ident()
    if module.protocol == "kwp":
        try:
            out["1A 80 ident"] = _show(Kwp(link, module.address).read_ident())
        except ObdMindError as exc:
            out["1A 80 ident"] = str(exc)
        return out
    uds = Uds(link, module.address)
    for did, name in IDENT_DIDS:
        try:
            out[f"{did:04X} {name}"] = _show(uds.read_did(did))
        except NegativeResponse as exc:
            out[f"{did:04X} {name}"] = f"NRC 0x{exc.nrc:02X} {exc.name}"
        except LinkError as exc:
            out[f"{did:04X} {name}"] = str(exc)
    return out


# ---------------------------------------------------------------------------------------------
# Trouble codes
# ---------------------------------------------------------------------------------------------
def _gmlan_possible(addr: Address) -> bool:
    return addr.scheme == "can" and not addr.bits29 and addr.ext < 0


def read_module_dtcs(link: Link, addr: Address, protocol: str = "auto") -> Tuple[List[dtcmod.Dtc], str]:
    """Read a module's codes with its protocol; when the protocol is "auto", or the module says the
    service is not supported, try the others (UDS 19 02 2D, KWP2000 18 02 FF 00, GMLAN A9 81 12;
    all reads)."""
    if protocol == "gmlan":
        return Gmlan(link, addr).read_dtcs(), "gmlan"
    order = ["kwp", "uds"] if protocol == "kwp" else ["uds", "kwp"]
    if protocol == "auto" and _gmlan_possible(addr):
        order.append("gmlan")
    last: Optional[Exception] = None
    for proto in order:
        try:
            client = {"kwp": Kwp, "uds": Uds, "gmlan": Gmlan}[proto](link, addr)
            return client.read_dtcs(), proto
        except NegativeResponse as exc:
            last = exc
            if protocol != "auto" and exc.nrc not in (0x11, 0x00):
                raise
        except NoResponse as exc:   # GMLAN: nothing on the 0x5xx ID
            if proto != "gmlan":
                raise
            last = exc
        except LinkError as exc:    # link cannot listen to raw frames
            if proto != "gmlan":
                raise
            last = exc
    assert last is not None
    raise last


def _module_dtcs(link: Link, m: Module, make: str) -> Dict[str, Any]:
    try:
        used = m.protocol
        if m.dtc_request:
            req = bytes.fromhex(m.dtc_request.replace(" ", ""))
            ans = check(req, link.request(m.address, req, 2.0))
            codes = (dtcmod.parse_kwp_18(ans) if ans[0] == 0x58 else dtcmod.parse_uds_19_02(ans)) or []
        else:
            codes, used = read_module_dtcs(link, m.address, m.protocol)
        for d in codes:
            d.module = m.name
        codesmod.annotate(codes, make)
        out: Dict[str, Any] = {"ok": True, "address": m.address.key(), "dtcs": [d.to_dict() for d in codes]}
        if not m.dtc_request and m.protocol not in (used, ""):
            out["protocol_found"] = used
        return out
    except NoResponse as exc:
        return {"ok": False, "address": m.address.key(), "error": str(exc), "no_response": True}
    except ObdMindError as exc:
        return {"ok": False, "address": m.address.key(), "error": str(exc)}


# Some modules stay silent for several seconds after a generic OBD-II request (a 2015 BMW Z4's
# transmission: about 5-9 s). So: profile modules first, generic OBD-II last, and one retry for
# modules that did not answer, no sooner than this many seconds after the last OBD-II request.
OBD_QUIET_S = 10.0


def scan_dtcs(link: Link, profile: Optional[Profile] = None, modules: Optional[List[str]] = None,
              generic: bool = True, obd_sent_at: Optional[float] = None,
              progress: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Read trouble codes from every profile module and the emissions ECUs (generic OBD-II).
    obd_sent_at: time.monotonic() of a generic OBD request just made (e.g. the VIN read)."""
    import time

    say = progress or (lambda s: None)

    report: Dict[str, Any] = {"time": datetime.datetime.now().isoformat(timespec="seconds"), "modules": {}}
    make = profile.make if profile else ""
    do_generic = generic and "obd" in link.schemes
    if do_generic:
        report["modules"]["generic OBD-II"] = None          # keeps it first in the report
    todo = [m for m in (profile.modules if profile else []) if not modules or m.name in modules]
    for i, m in enumerate(todo, 1):
        if m.address.scheme not in link.schemes:
            report["modules"][m.name] = {"ok": False, "error": f"not reachable over {link.name}"}
        else:
            say(f"  {m.name}")
            report["modules"][m.name] = _module_dtcs(link, m, make)
        say(f"  ... {i}/{len(todo)}")
    if do_generic:
        say("  generic OBD-II")
        try:
            obd = Obd2(link)
            codes = obd.read_dtcs()
            codesmod.annotate(codes, make)
            report["modules"]["generic OBD-II"] = {"ok": True, "dtcs": [d.to_dict() for d in codes]}
            say("  generic OBD-II freeze frame")
            try:
                report["modules"]["generic OBD-II"]["freeze_frames"] = obd.freeze_frames()
            except ObdMindError as exc:
                report["modules"]["generic OBD-II"]["freeze_frames_error"] = str(exc)
            say("  generic OBD-II readiness, test results, current data, vehicle information")
            report["modules"]["generic OBD-II"]["obd_data"] = obd.report_data(is_can(link))
        except ObdMindError as exc:
            report["modules"]["generic OBD-II"] = {"ok": False, "error": str(exc)}
        obd_sent_at = time.monotonic()
    silent = [m for m in todo if (report["modules"].get(m.name) or {}).get("no_response")]
    if silent and obd_sent_at is not None:
        wait = OBD_QUIET_S - (time.monotonic() - obd_sent_at)
        if wait > 0:
            say(f"waiting {wait:.0f} s for {len(silent)} module(s) that went quiet after the OBD-II request")
            time.sleep(wait)
    for m in silent:
        say(f"  retrying {m.name}")
        r = _module_dtcs(link, m, make)
        if r.get("ok"):
            r["retried"] = True
        report["modules"][m.name] = r
    for r in report["modules"].values():
        if r:
            r.pop("no_response", None)
    report["total"] = sum(len(v.get("dtcs", [])) for v in report["modules"].values() if v)
    return report


def plan_clear_dtcs(profile: Optional[Profile], modules: Optional[List[str]] = None,
                    generic: bool = True) -> Plan:
    steps: List[Step] = []
    clear = {"kwp": "14 FF 00", "gmlan": "04"}
    if generic:
        steps.append(Step("obd", "04", "generic OBD-II mode 04: clear codes and readiness monitors"))
    unconfirmed, tested_where = [], []
    for m in (profile.modules if profile else []):
        if modules and m.name not in modules:
            continue
        req = str(m.raw.get("clear_request") or clear.get(m.protocol, "14 FF FF FF"))
        steps.append(Step(m.address.key(), req, f"clear fault memory of {m.name}"))
        if m.raw.get("clear_tested_on"):         # a shared (family) profile: tested on which models
            ok, where = profiles.recipe_tested(profile, {"tested_on": m.raw["clear_tested_on"]})
            (tested_where if ok else unconfirmed).append(f"{m.name} ({req}): {where}")
        elif m.raw.get("clear_request") and not m.raw.get("clear_verified"):
            unconfirmed.append(f"{m.name} ({req}): not yet confirmed on a vehicle.")
    notes = "Clearing codes also resets readiness monitors (emissions tests)." if generic else ""
    notes = " ".join([notes] + tested_where + unconfirmed).strip()
    return Plan("Clear trouble codes", profile.name if profile else "generic OBD-II", steps,
                verified=not unconfirmed, notes=notes, profile=profile.id if profile else "")


# ---------------------------------------------------------------------------------------------
# Service reminder
# ---------------------------------------------------------------------------------------------
def service_status(link: Link, profile: Profile) -> Dict[str, Any]:
    items = profile.service.get("status") or []
    if not items:
        raise ProfileError(f"profile {profile.id} has no service status identifiers yet")
    out: Dict[str, Any] = {}
    for it in items:
        m = profile.module(it["module"])
        name = it["name"]
        try:
            raw = Uds(link, m.address).read_did(it["did"])
            stored = codec.decode(it.get("type", "hex"), raw, it.get("mul", 1), it.get("div", 1), it.get("add", 0))
            value, unit = units.show(stored, it.get("unit", ""))
            out[name] = {"value": value, "unit": unit, "raw": raw.hex(" ").upper(),
                         "verified": bool(it.get("verified", False))}
            if unit != it.get("unit", ""):
                out[name]["stored"] = f"{stored} {it.get('unit', '')}"     # what the vehicle keeps
        except (ObdMindError, ValueError) as exc:
            out[name] = {"error": str(exc)}
    return out


def service_reset_params(profile: Profile) -> Dict[str, str]:
    reset = profile.service.get("reset") or {}
    return units.param_help(dict(reset.get("params") or {}))


def plan_service_reset(profile: Profile, params: Dict[str, Any]) -> Plan:
    reset = profile.service.get("reset")
    if not reset:
        raise ProfileError(f"profile {profile.id} has no service-reset recipe yet")
    params = units.distance_params(params)
    missing = [k for k in (reset.get("params") or {}) if k not in params]
    if missing:
        raise ProfileError(f"missing parameters: {', '.join(missing)} "
                           f"({json.dumps(reset.get('params'))})")
    steps = []
    for s in reset.get("steps") or []:
        m = profile.module(s["module"])
        req = codec.render(s["request"], params)
        steps.append(Step(m.address.key(), req.hex(" ").upper(), s.get("description", ""), s.get("expect", "")))
    tested, where = profiles.recipe_tested(profile, reset)
    notes = " ".join(x for x in (where, str(reset.get("notes", "")).strip()) if x)
    return Plan(f"Service reminder reset ({profile.name})", profile.name, steps,
                verified=tested, notes=notes, profile=profile.id)


# ---------------------------------------------------------------------------------------------
# Catalogue comparison (how closely a module matches a documented module)
# ---------------------------------------------------------------------------------------------
def compare_catalog(link: Link, addr: Address, catalog: Dict[str, Any]) -> Dict[str, Any]:
    """Read every readable identifier of a catalogue from one module and decode the answers."""
    from .catalog.sgbd import decode

    uds = Uds(link, addr)
    answered: Dict[str, Any] = {}
    rejected = no_reply = 0
    for e in catalog["dids"]:
        try:
            raw = uds.read_did(e["did"])
        except NegativeResponse:
            rejected += 1
            continue
        except LinkError:
            no_reply += 1
            continue
        answered[f"{e['did']:04X} {e['name']}"] = {"raw": raw.hex(" ").upper(), "fields": decode(e, raw)}
    return {"catalog": catalog["source"], "module_doc": catalog["ecu"], "total": len(catalog["dids"]),
            "answered_count": len(answered), "rejected": rejected, "no_reply": no_reply,
            "answered": answered}
