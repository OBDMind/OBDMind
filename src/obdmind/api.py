"""One session object used by the CLI, the MCP server (AI agents) and the UI.

    s = Session.open("mx:COM12", profile="bmw-z4-e89")
    s.identify(); s.scan_dtcs(); s.read_did("dme", 0xF190)
    plan = s.plan_service_reset({"date": "2027-06-01", "mi": 6000})   # a file, not sent

Every request goes through the safety gate (safety.GuardedLink) and the audit log.
"""

from __future__ import annotations

import pathlib
from typing import Any, Dict, List, Optional

from . import features, profiles
from .errors import ProfileError
from .links import RecordingLink, open_link
from .links.base import Address, Link
from .plans import Plan
from .protocols.uds import Uds, check
from .safety import AuditLog, GuardedLink, is_read_only


class Session:
    def __init__(self, link: Link, profile: Optional[profiles.Profile] = None,
                 audit: Optional[AuditLog] = None) -> None:
        self.link = link if isinstance(link, GuardedLink) else GuardedLink(link, audit)
        self.profile = profile

    @classmethod
    def open(cls, spec: str, profile: Optional[str] = None, record: Optional[str] = None,
             verbose: bool = False) -> "Session":
        link = open_link(spec, verbose=verbose)
        if record:
            link = RecordingLink(link, pathlib.Path(record))
        return cls(link, profiles.get(profile) if profile else None)

    def close(self) -> None:
        self.link.close()

    def __enter__(self) -> "Session":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    # -- profile --------------------------------------------------------------------------------
    def use_profile(self, profile_id: str) -> Dict[str, Any]:
        self.profile = profiles.get(profile_id)
        return self.profile.summary()

    def _need_profile(self) -> profiles.Profile:
        if not self.profile:
            raise ProfileError("no vehicle profile selected (identify the vehicle or pick one)")
        return self.profile

    def _addr(self, module: str) -> Address:
        if ":" in module or module == "obd":
            return Address.parse(module)
        return self._need_profile().module(module).address

    # -- reads ----------------------------------------------------------------------------------
    def identify(self) -> Dict[str, Any]:
        import time

        info = features.identify(self.link, self.profile)
        if info.get("vin_source") == "obd mode 09":
            self._obd_at = time.monotonic()
        if not self.profile and len(info.get("matching_profiles") or []) == 1:
            self.use_profile(info["matching_profiles"][0])
            info["profile_selected"] = self.profile.id
        return info

    def scan_vehicle(self, make: Optional[str] = None, deep: bool = False, write: bool = True,
                     keep_vin: bool = False, progress: Any = None) -> Dict[str, Any]:
        """No profile needed: find modules, read identification and codes, write a capture and
        a draft profile (~/.obdmind). Read-only."""
        from . import discovery

        cap = discovery.scan_vehicle(self.link, make, deep, progress=progress)
        files = discovery.write_files(cap, keep_vin=keep_vin) if write else {}
        if not write and not keep_vin and cap["vehicle"].get("vin"):
            discovery._hide_vin_everywhere(cap, cap["vehicle"]["vin"])
        return {"capture": cap, "files": files, "summary": discovery.summary_lines(cap)}

    def read_view(self, scan: bool = False, keep_vin: bool = False, progress: Any = None) -> Any:
        """Everything a UI shows: identify the vehicle, then read every module's codes, as a
        ui.model.ReadView. Uses the matching profile when there is one (faster, named modules),
        otherwise scans every address (and writes the capture and draft profile like `scan`).
        Read-only."""
        import time

        from .ui import model

        say = progress or (lambda s: None)
        t0 = time.monotonic()
        say("identifying the vehicle")
        ident = self.identify()
        if self.profile and not scan:
            say(f"reading codes with profile {self.profile.id}")
            report = self.scan_dtcs(progress=progress)
            bus = (self.link.bus or {}).get("name", "")
            saved = self._save_read_capture(ident, report, bus, keep_vin)
            say(f"capture: {saved}")
            return model.from_dtc_report(report, ident, self.profile.id, self.profile.name, self.link.name,
                                         round(time.monotonic() - t0, 1), keep_vin, bus)
        if not scan and ident.get("matching_profiles"):
            say(f"several profiles match ({', '.join(ident['matching_profiles'][:4])}): scanning instead")
        r = self.scan_vehicle(keep_vin=keep_vin, progress=progress)
        view = model.from_capture(r["capture"], keep_vin)
        if ident.get("description") and view.title.endswith("vehicle"):
            view.title = ident["description"]
        return view

    def _save_read_capture(self, ident: Dict[str, Any], report: Dict[str, Any], bus: str,
                           keep_vin: bool) -> str:
        """Keep what a profile read saw (identification and every module's answers) in
        ~/.obdmind/captures, like a scan does, so later reads can be compared. VIN hidden unless
        keep_vin."""
        import json
        import time

        from . import discovery, paths

        cap: Dict[str, Any] = {"kind": "profile-read", "time": time.strftime("%Y-%m-%dT%H:%M:%S"),
                               "profile": self.profile.id if self.profile else None, "link": self.link.name,
                               "bus": bus, "vehicle": json.loads(json.dumps(ident, default=str)),
                               "codes": json.loads(json.dumps(report, default=str))}
        text = json.dumps(cap, indent=2, ensure_ascii=False)
        vin = cap["vehicle"].get("vin") or ""
        if vin and not keep_vin:
            text = text.replace(vin, discovery.mask_vin(vin) or "")
        cdir = paths.home() / "captures"
        cdir.mkdir(parents=True, exist_ok=True)
        path = cdir / f"{cap['profile'] or 'vehicle'}-read-{time.strftime('%Y%m%dT%H%M%S')}.json"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def discover_modules(self) -> List[str]:
        scan = self._need_profile().scan
        found = features.discover_modules(self.link, scan.get("scheme", "bmw"), int(scan.get("from", 0)),
                                          int(scan.get("to", 0xFF)), scan.get("skip"))
        return [Address.bmw(a).key() if scan.get("scheme", "bmw") == "bmw" else Address.can(a).key()
                for a in found]

    def module_ident(self, module: str) -> Dict[str, Any]:
        prof = self._need_profile()
        return features.module_ident(self.link, prof.module(module))

    def scan_dtcs(self, modules: Optional[List[str]] = None, generic: bool = True,
                  progress: Any = None) -> Dict[str, Any]:
        return features.scan_dtcs(self.link, self.profile, modules, generic, getattr(self, "_obd_at", None),
                                  progress)

    def read_did(self, module: str, did: int) -> Dict[str, Any]:
        raw = Uds(self.link, self._addr(module)).read_did(did)
        return {"module": module, "did": f"{did:04X}", "raw": raw.hex(" ").upper(),
                "ascii": "".join(chr(c) if 0x20 <= c <= 0x7E else "." for c in raw)}

    def send_read_request(self, module: str, request_hex: str) -> Dict[str, Any]:
        """Any request whose service is read-only (others are refused by the safety gate)."""
        req = bytes.fromhex(request_hex.replace(" ", ""))
        if not is_read_only(req):
            raise PermissionError("only read-only services are allowed here; changes go through a plan")
        ans = self.link.request(self._addr(module), req, 2.0)
        out: Dict[str, Any] = {"answer": ans.hex(" ").upper()}
        try:
            check(req, ans)
            out["positive"] = True
        except Exception as exc:  # noqa: BLE001
            out.update(positive=False, detail=str(exc))
        return out

    def service_status(self) -> Dict[str, Any]:
        return features.service_status(self.link, self._need_profile())

    def compare_catalog(self, module: str, catalog: str) -> Dict[str, Any]:
        from .catalog.sgbd import load_catalog

        prof = self.profile
        return features.compare_catalog(self.link, self._addr(module),
                                        load_catalog(catalog, prof.make if prof else "bmw"))

    # -- plans (never sent here) ---------------------------------------------------------------
    def plan_service_reset(self, params: Dict[str, Any], created_by: str = "obdmind") -> Plan:
        plan = features.plan_service_reset(self._need_profile(), params)
        plan.created_by = created_by
        plan.save()
        return plan

    def plan_clear_dtcs(self, modules: Optional[List[str]] = None, generic: bool = True,
                        created_by: str = "obdmind") -> Plan:
        plan = features.plan_clear_dtcs(self.profile, modules, generic)
        plan.created_by = created_by
        plan.save()
        return plan
