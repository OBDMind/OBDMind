"""UI-neutral view of one read: which vehicle, which modules answered, which codes they hold.

Every UI displays a ReadView; none of them talks to the protocol layers. Build one with
from_dtc_report() (a profile-based code read) or from_capture() (a scan without a profile).
"""

from __future__ import annotations

import dataclasses
import datetime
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
    bus: str = ""                 # "ISO 15765-4 CAN 11-bit 500 kbps", "SAE J1850 VPW (10.4 kbaud)", ...
    time: str = ""                # ISO time of the read
    duration_s: Optional[float] = None
    modules: List[ModuleView] = dataclasses.field(default_factory=list)
    notes: List[str] = dataclasses.field(default_factory=list)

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


def _mask(vin: Optional[str], keep_vin: bool) -> str:
    if not vin:
        return ""
    return vin if keep_vin or len(vin) != 17 else vin[:11] + "******"


def from_dtc_report(report: Dict[str, Any], identity: Optional[Dict[str, Any]] = None,
                    profile_id: str = "", profile_name: str = "", link: str = "",
                    duration_s: Optional[float] = None, keep_vin: bool = False,
                    bus: str = "") -> ReadView:
    """From features.scan_dtcs() (obdmind dtc) plus features.identify()."""
    ident = identity or {}
    view = ReadView(title=ident.get("description") or profile_name or "Vehicle",
                    vin=_mask(ident.get("vin"), keep_vin), profile=profile_id,
                    method="code read (profile)", link=link or ident.get("link", ""),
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


def from_capture(cap: Dict[str, Any], keep_vin: bool = False) -> ReadView:
    """From a scan capture (obdmind scan, or a saved capture file)."""
    v = cap.get("vehicle") or {}
    make = str(v.get("make") or "")
    view = ReadView(title=_title(v),
                    vin=_mask(v.get("vin"), keep_vin), profile="", method="scan (no profile)",
                    link=str(cap.get("link", "")), bus=str((cap.get("bus") or {}).get("name", "")),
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
