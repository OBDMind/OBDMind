"""UI-neutral view of one read: which vehicle, which modules answered, which codes they hold.

Every UI displays a ReadView; none of them talks to the protocol layers. Build one with
from_dtc_report() (a profile-based code read) or from_capture() (a scan without a profile).
"""

from __future__ import annotations

import dataclasses
import datetime
import json
from typing import Any, Dict, List, Optional

NA = "n/a"


@dataclasses.dataclass
class CodeView:
    code: str
    description: str              # NA when no table knows the code
    state: str = ""               # "stored, not present now", "active now, confirmed", ...
    failure_type: str = ""
    category: str = ""
    description_source: str = ""
    status: Optional[int] = None


@dataclasses.dataclass
class FreezeValue:
    name: str
    value: Any                    # in the vehicle's metric unit; UIs convert for display (units.show)
    unit: str = ""
    pid: str = ""


@dataclasses.dataclass
class FreezeFrameView:
    """Generic OBD-II freeze frame: what an emissions ECU saw when it stored a code."""
    ecu: str                      # "can:7E8"
    code: str                     # the code that caused the frame
    description: str = NA
    values: List[FreezeValue] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class MonitorView:
    name: str                     # "catalyst", "evaporative system", ...
    kind: str                     # "continuous" or "non-continuous"
    since_clear: str              # "complete" / "not complete"
    this_cycle: Optional[str] = None   # "complete" / "not complete" / "disabled"; None: ECU has no PID 41


@dataclasses.dataclass
class ReadinessView:
    ecu: str
    mil_on: bool
    dtc_count: int
    ignition: str                 # "spark" or "compression (diesel)"
    monitors: List[MonitorView] = dataclasses.field(default_factory=list)

    @property
    def not_complete(self) -> List[str]:
        return [m.name for m in self.monitors if m.since_clear != "complete"]


@dataclasses.dataclass
class TestView:
    """One on-board test result (mode 06) or O2 sensor test (mode 05); values metric."""
    ecu: str
    monitor: str
    test: str
    value: Any
    min: Any = None
    max: Any = None
    unit: str = ""
    passed: Optional[bool] = None


@dataclasses.dataclass
class EcuInfoView:
    """Mode 09 identification of one emissions ECU."""
    ecu: str
    name: str = ""
    calibration_ids: List[str] = dataclasses.field(default_factory=list)
    cvns: List[str] = dataclasses.field(default_factory=list)
    in_use: Optional[Dict[str, Any]] = None   # {"drive cycles", "ignition cycles", "monitors": [...]}


@dataclasses.dataclass
class ObdDataView:
    """Generic OBD-II data beyond codes. A part is None when it was not read (or does not apply
    to the bus: mode 06 on CAN, mode 05 on the older buses); errors[part] says why it failed."""
    can: bool = True
    readiness: Optional[List[ReadinessView]] = None
    monitor_tests: Optional[List[TestView]] = None
    o2_tests: Optional[List[TestView]] = None
    current_data: Optional[Dict[str, List[FreezeValue]]] = None
    other_supported: Dict[str, List[str]] = dataclasses.field(default_factory=dict)
    vehicle_info: Optional[List[EcuInfoView]] = None
    errors: Dict[str, str] = dataclasses.field(default_factory=dict)


@dataclasses.dataclass
class ModuleView:
    name: str
    address: str = ""
    answered: bool = True
    note: str = ""                # why there are no codes: "no response", "code reads not supported", ...
    codes: List[CodeView] = dataclasses.field(default_factory=list)


@dataclasses.dataclass
class ReadView:
    title: str                    # "2015 BMW Z4 sDrive28i (2.0 L, Roadster)"
    vin: str = ""                 # serial part hidden unless asked otherwise
    profile: str = ""             # profile id, or "" for a scan without one
    method: str = ""              # "code read (profile)" or "scan (no profile)"
    link: str = ""
    adapter: str = ""             # "OBDLink MX, firmware STN1155 v4.0.2 (ELM327 v1.3a)"; "" when unknown
    battery_v: Optional[float] = None   # battery voltage the adapter measured at the OBD port
    bus: str = ""                 # "ISO 15765-4 CAN 11-bit 500 kbps", "SAE J1850 VPW (10.4 kbaud)", ...
    time: str = ""                # ISO time of the read
    duration_s: Optional[float] = None
    modules: List[ModuleView] = dataclasses.field(default_factory=list)
    notes: List[str] = dataclasses.field(default_factory=list)
    # None: not read (no generic OBD-II, or a capture older than freeze-frame support); []: none stored
    freeze_frames: Optional[List[FreezeFrameView]] = None
    freeze_note: str = ""         # why they could not be read
    obd: Optional[ObdDataView] = None   # None: not read (no generic OBD-II, or an older capture)

    @property
    def total_codes(self) -> int:
        return sum(len(m.codes) for m in self.modules)

    @property
    def modules_answered(self) -> int:
        return sum(1 for m in self.modules if m.answered)

    def to_dict(self) -> Dict[str, Any]:
        d = dataclasses.asdict(self)
        d.update(total_codes=self.total_codes, modules_answered=self.modules_answered)
        return d


def _code(d: Dict[str, Any]) -> CodeView:
    return CodeView(code=str(d.get("code", "?")), description=d.get("description") or NA,
                    state=d.get("state") or "", failure_type=d.get("failure_type") or "",
                    category=d.get("category") or "", description_source=d.get("description_source") or "",
                    status=d.get("status"))


def _tests(items: Optional[List[Dict[str, Any]]]) -> Optional[List[TestView]]:
    if items is None:
        return None
    return [TestView(str(t.get("ecu", "")), str(t.get("monitor", "")), str(t.get("test", "")), t.get("value"),
                     t.get("min"), t.get("max"), str(t.get("unit") or ""), t.get("passed")) for t in items]


def _obd(src: Dict[str, Any]) -> Optional[ObdDataView]:
    """ObdDataView from a generic OBD-II result holding "obd_data" (Obd2.report_data)."""
    d = src.get("obd_data")
    if not isinstance(d, dict):
        return None
    view = ObdDataView(can=bool(d.get("can", True)),
                       errors={k[:-6]: str(v) for k, v in d.items() if k.endswith("_error")})
    if d.get("readiness") is not None:
        view.readiness = [ReadinessView(ecu, bool(r.get("mil_on")), int(r.get("dtc_count") or 0),
                                        str(r.get("ignition", "")),
                                        [MonitorView(str(m.get("name", "")), str(m.get("kind", "")),
                                                     str(m.get("since_clear", "")), m.get("this_cycle"))
                                         for m in r.get("monitors") or []])
                          for ecu, r in sorted(d["readiness"].items())]
    view.monitor_tests = _tests(d.get("monitor_tests"))
    view.o2_tests = _tests(d.get("o2_tests"))
    cur = d.get("current_data")
    if cur is not None:
        view.current_data = {ecu: [FreezeValue(str(v.get("name", "")), v.get("value"), str(v.get("unit") or ""),
                                               str(v.get("pid", ""))) for v in vals]
                             for ecu, vals in sorted((cur.get("values") or {}).items())}
        view.other_supported = dict(cur.get("other_supported") or {})
    info = d.get("vehicle_info")
    if info is not None:
        view.vehicle_info = [EcuInfoView(ecu, ", ".join(i.get("ecu name") or []), list(i.get("calibration ids") or []),
                                         list(i.get("calibration verification numbers") or []),
                                         i.get("in-use performance"))
                             for ecu, i in sorted(info.items())]
    return view


def _freeze(src: Dict[str, Any], make: str) -> tuple:
    """(freeze_frames, freeze_note) from a generic OBD-II result holding "freeze_frames"."""
    if "freeze_frames_error" in src:
        return None, str(src["freeze_frames_error"])
    if "freeze_frames" not in src:
        return None, ""
    from .. import codes as codesmod
    from ..protocols.dtc import Dtc

    known = {str(c.get("code")): c.get("description") for c in src.get("dtcs") or [] if c.get("description")}
    out = []
    for f in src.get("freeze_frames") or []:
        d = Dtc(str(f.get("code", "?")), str(f.get("raw", "")), "obd mode 02")
        if d.code in known:          # the same code in the code list, described with the profile's make
            d.description = str(known[d.code])
        else:
            codesmod.annotate([d], make)
        out.append(FreezeFrameView(str(f.get("ecu", "")), d.code, d.description or NA,
                                   [FreezeValue(str(v.get("name", "")), v.get("value"), str(v.get("unit") or ""),
                                                str(v.get("pid", ""))) for v in f.get("values") or []]))
    return out, ""


def adapter_text(info: Optional[Dict[str, Any]]) -> str:
    """One line for the adapter (Link.adapter): its name, then firmware, then the ELM327 version it
    emulates."""
    if not info:
        return ""
    name = str(info.get("hardware") or info.get("paired name") or "")
    fw = str(info.get("firmware") or "")
    elm = str(info.get("elm") or "")
    text = ", ".join(x for x in (name, fw and f"firmware {fw}") if x)
    if elm and elm != fw:
        text = f"{text} ({elm})" if text else elm
    return text


def _mask(vin: Optional[str], keep_vin: bool) -> str:
    if not vin:
        return ""
    return vin if keep_vin or len(vin) != 17 else vin[:11] + "******"


def from_dtc_report(report: Dict[str, Any], identity: Optional[Dict[str, Any]] = None,
                    profile_id: str = "", profile_name: str = "", link: str = "",
                    duration_s: Optional[float] = None, keep_vin: bool = False,
                    bus: str = "", adapter: Optional[Dict[str, Any]] = None,
                    battery_v: Optional[float] = None) -> ReadView:
    """From features.scan_dtcs() (obdmind dtc) plus features.identify()."""
    ident = identity or {}
    view = ReadView(title=ident.get("description") or profile_name or "Vehicle",
                    vin=_mask(ident.get("vin"), keep_vin), profile=profile_id,
                    method="code read (profile)", link=link or ident.get("link", ""),
                    adapter=adapter_text(adapter), battery_v=battery_v,
                    bus=bus or ident.get("bus", ""),
                    time=report.get("time") or _now(), duration_s=duration_s)
    for name, r in (report.get("modules") or {}).items():
        r = r or {}
        if r.get("ok"):
            view.modules.append(ModuleView(name, r.get("address", "obd" if name == "generic OBD-II" else ""),
                                           codes=[_code(d) for d in r.get("dtcs") or []]))
        else:
            err = str(r.get("error") or "no answer")
            view.modules.append(ModuleView(name, r.get("address", ""), answered=False,
                                           note="no response" if "no response" in err else err))
    generic = (report.get("modules") or {}).get("generic OBD-II") or {}
    view.freeze_frames, view.freeze_note = _freeze(generic, str(ident.get("make") or ""))
    view.obd = _obd(generic)
    return view


def _redescribe(dtcs: List[Dict[str, Any]], make: str, module: str) -> List[Dict[str, Any]]:
    """Describe codes with today's tables (a saved capture may predate them)."""
    from .. import codes as codesmod
    from ..protocols.dtc import Dtc

    out = []
    for d in dtcs:
        obj = Dtc(str(d.get("code", "")), str(d.get("raw", "")), str(d.get("source", "")), d.get("status"),
                  list(d.get("flags") or []), str(d.get("description") or ""), module)
        codesmod.annotate([obj], make)
        out.append({**d, **{k: v for k, v in obj.to_dict().items() if v not in ("", None, [])}})
    return out


def _title(v: Dict[str, Any]) -> str:
    if v.get("description"):
        return str(v["description"])
    from ..vin import make_title, model_year

    year = model_year(v.get("vin") or "") if v.get("vin") else None
    make = make_title(str(v.get("make") or "unknown"))
    return f"{year} {make} vehicle" if year else f"{make} vehicle"


def _from_read_capture(cap: Dict[str, Any], keep_vin: bool) -> ReadView:
    """A profile read's capture (api.Session._save_read_capture): its code report, with module names
    taken from today's profile where the address still matches (names improve as modules are
    identified)."""
    report = json.loads(json.dumps(cap.get("codes") or {}))
    pid, pname = str(cap.get("profile") or ""), ""
    try:
        from .. import profiles

        prof = profiles.get(pid) if pid else None
    except Exception:
        prof = None
    if prof:
        pname = prof.name
        names = {str(m["address"]): m.get("name") for m in prof.raw.get("modules") or [] if m.get("address")}
        mods, renamed = report.get("modules") or {}, {}
        for k, r in mods.items():
            new = names.get(str((r or {}).get("address") or "-")) or k
            if k == "generic OBD-II" or new in mods or new in renamed:
                new = k                         # generic OBD-II shares the engine's address
            renamed[new] = r
        report["modules"] = renamed
    bus = cap.get("bus")
    return from_dtc_report(report, cap.get("vehicle") or {}, pid, pname, str(cap.get("link", "")),
                           cap.get("duration_s"), keep_vin,
                           bus.get("name", "") if isinstance(bus, dict) else str(bus or ""),
                           adapter=cap.get("adapter"), battery_v=cap.get("battery_v"))


def from_capture(cap: Dict[str, Any], keep_vin: bool = False) -> ReadView:
    """From a saved capture: a scan (obdmind scan) or a profile read (obdmind report)."""
    if cap.get("kind") == "profile-read":
        return _from_read_capture(cap, keep_vin)
    v = cap.get("vehicle") or {}
    make = str(v.get("make") or "")
    view = ReadView(title=_title(v),
                    vin=_mask(v.get("vin"), keep_vin), profile="", method="scan (no profile)",
                    link=str(cap.get("link", "")), adapter=adapter_text(cap.get("adapter")),
                    battery_v=cap.get("battery_v"),
                    bus=str((cap.get("bus") or {}).get("name", "")),
                    time=cap.get("time") or _now(), duration_s=cap.get("duration_s"))
    probe = cap.get("probe") or {}
    if probe.get("skipped"):
        view.notes.append(f"Older vehicle bus ({view.bus}): only the engine and emissions codes (generic "
                          "OBD-II) can be read on it; other modules were not searched for.")
    if probe.get("stopped"):
        view.notes.append(f"The read was stopped early: the adapter reported errors on the vehicle bus "
                          f"({probe['stopped']}). Nothing more was sent.")
    g = cap.get("generic") or {}
    if "dtcs" in g or "dtcs_error" in g:
        view.modules.append(ModuleView("generic OBD-II", "obd", answered="dtcs" in g,
                                       note=g.get("dtcs_error", ""),
                                       codes=[_code(d) for d in _redescribe(g.get("dtcs") or [], make, "")]))
    view.freeze_frames, view.freeze_note = _freeze(g, make)
    view.obd = _obd(g)
    for m in cap.get("modules") or []:
        if m.get("same_as"):
            continue                              # the same module answering on a second address
        note = m.get("dtc_error", "") if m.get("dtcs") is None else ""
        view.modules.append(ModuleView(m.get("name", "?"), m.get("address", ""), note=note,
                                       codes=[_code(d) for d in _redescribe(m.get("dtcs") or [], make,
                                                                            m.get("name", ""))]))
    for addr in cap.get("missing_since_last_time") or []:
        view.modules.append(ModuleView(f"(seen before) {addr}", addr, answered=False, note="no response"))
    return view


def _now() -> str:
    return datetime.datetime.now().isoformat(timespec="seconds")
