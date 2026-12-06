"""`obdmind ui`: a window with buttons (see docs/ui.md and docs/ui_plan.md).

The page (page.html) calls the public methods of `Api`. In the pywebview window it calls them through
pywebview's JavaScript bridge (no network server). Without pywebview, or with --browser, a small
server on 127.0.0.1 serves the page to the default browser (server.py).

Changes to the vehicle: the window makes a plan, shows its exact requests, and runs it only after
the person types yes in the dialog. Like `obdmind plan run`, it runs only plans this window has
shown; the MCP server has no such method.
"""
from __future__ import annotations

import getpass
import pathlib
import subprocess
import sys
import threading
from typing import Any, Callable, Dict, List, Optional

from ... import __version__

PAGE = pathlib.Path(__file__).with_name("page.html")

# The methods the page may call (the browser server refuses every other name).
METHODS = ("version", "adapters", "status", "connect", "disconnect", "read_codes", "save_report",
           "sensors", "record_start", "record_stop", "record_state", "clear_plan", "run_plan",
           "open_folder", "units", "set_units", "service_info", "service_plan", "share_options", "share_make")


def _expected() -> tuple:
    from ...errors import ObdMindError

    try:
        from serial import SerialException
    except ImportError:                                  # pragma: no cover
        SerialException = OSError
    return (ObdMindError, SerialException, OSError, KeyError, ValueError)


EXPECTED = _expected()     # shown as a message; anything else is a bug


def _crash(exc: BaseException) -> str:
    from ... import crash

    try:
        return crash.message(crash.write(exc, ["ui"]))
    except Exception:                                    # noqa: BLE001
        return f"OBDMind hit a bug: {type(exc).__name__}: {exc}"


class Api:
    """What the page can ask for. One operation at a time: the adapter is one serial line."""

    def __init__(self) -> None:
        self._session: Any = None
        self._lock = threading.Lock()
        self._status = ""
        self._vehicle = ""
        self._report_html = ""
        self._shown_plans: Dict[str, Any] = {}       # plan id -> Plan, shown in this window
        self._rec: Dict[str, Any] = {}
        self.save_dialog: Optional[Callable[[str], Optional[str]]] = None   # set by run()
        import os

        self._env_units = os.environ.get("OBDMIND_UNITS", "")   # set on this computer: commands use it

    # -- helpers ----------------------------------------------------------------------------
    def _say(self, text: str) -> None:
        self._status = text

    def _run(self, fn: Callable[[], Dict[str, Any]], need_session: bool = True) -> Dict[str, Any]:
        """Run one operation with the adapter to itself; errors go to the page, not a crash."""
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "error": "busy: wait for the current operation to finish"}
        try:
            if need_session and not self._session:
                return {"ok": False, "error": "connect to a vehicle first"}
            return fn()
        except EXPECTED as e:
            return {"ok": False, "error": str(e) or type(e).__name__}
        except Exception as e:                           # a bug: a crash report, as in the CLI
            return {"ok": False, "error": _crash(e)}
        finally:
            self._status = ""
            self._lock.release()

    # -- general ----------------------------------------------------------------------------
    def version(self) -> str:
        return __version__

    def status(self) -> str:
        """The current step of a long operation; the page polls it."""
        return self._status

    def units(self) -> Dict[str, Any]:
        """The units in use, and whether OBDMIND_UNITS (which wins over the setting) is set."""
        import os

        from ... import units

        return {"system": units.system(), "env": self._env_units, "saved": units.saved() or "us"}

    def set_units(self, choice: str) -> Dict[str, Any]:
        """Save the units for every OBDMind command and the window; the next read shows them."""
        import os

        from ... import units

        saved = units.save(choice or "us")
        os.environ["OBDMIND_UNITS"] = saved           # this window: the choice applies at once
        return {"ok": True, "system": saved, "env": self._env_units}

    def adapters(self) -> List[Dict[str, str]]:
        from ...links import choose

        try:
            found = choose.candidates()
        except Exception:
            found = list(choose.DEMOS)
        return [{"spec": spec, "label": label} for spec, label in found]

    # -- vehicle ----------------------------------------------------------------------------
    def connect(self, spec: str) -> Dict[str, Any]:
        def go() -> Dict[str, Any]:
            from ...api import Session

            self._close()
            self._say("opening the adapter")
            s = Session.open(spec)
            try:
                self._say("reading the battery voltage and the VIN")
                battery = s.link.battery_voltage()
                ident = s.identify()
            except Exception:
                s.close()
                raise
            self._session = s
            vin = ident.get("vin") or ""
            self._vehicle = ident.get("description") or "unknown vehicle"
            if spec.startswith("sim:") and "unknown" in self._vehicle.lower():
                self._vehicle = "simulated car"
            return {"ok": True, "vehicle": self._vehicle,
                    "vin": vin[:11] + "******" if len(vin) == 17 else vin,
                    "profile": ident.get("profile_selected") or "",
                    "battery": battery, "adapter": _adapter_text(s.link), "spec": spec}
        return self._run(go, need_session=False)

    def disconnect(self) -> Dict[str, Any]:
        return self._run(lambda: (self._close(), {"ok": True})[1], need_session=False)

    def _close(self) -> None:
        if self._session:
            self._session.close()
            self._session = None
        self._shown_plans.clear()

    def close(self) -> None:
        """The window closed: stop a recording, let go of the adapter."""
        if self._rec.get("stop"):
            self._rec["stop"].set()
            if self._rec.get("thread"):
                self._rec["thread"].join(5)
        self._close()

    # -- read codes -------------------------------------------------------------------------
    def read_codes(self, scan: bool = False) -> Dict[str, Any]:
        """Read every module's codes. scan=True: an unknown vehicle, so try every address instead of
        the profile's list (slower; also writes a capture and a draft profile, as `obdmind scan`)."""
        def go() -> Dict[str, Any]:
            from ..report import render

            view = self._session.read_view(scan=bool(scan), progress=self._say)
            self._report_html = render(view)
            codes = [{"module": m.name, "code": c.code, "text": c.description}
                     for m in view.modules for c in m.codes]
            return {"ok": True, "html": self._report_html, "codes": view.total_codes,
                    "modules": view.modules_answered, "list": codes, "title": view.title}
        return self._run(go)

    def save_report(self) -> Dict[str, Any]:
        """Save the last report with the system's Save dialog (in the browser, the page downloads it)."""
        if not self._report_html:
            return {"ok": False, "error": "read the codes first"}
        if not self.save_dialog:
            return {"ok": False, "download": True}
        from ... import paths

        name = f"report-{_slug(self._vehicle)}.html"
        where = self.save_dialog(str(paths.reports_dir() / name))
        if not where:
            return {"ok": False, "cancelled": True}
        pathlib.Path(where).write_text(self._report_html, encoding="utf-8")
        return {"ok": True, "path": where}

    # -- record sensors ---------------------------------------------------------------------
    def sensors(self) -> Dict[str, Any]:
        def go() -> Dict[str, Any]:
            from ... import sensorlog
            from ...protocols import j1979

            self._say("asking which sensors the vehicle supports")
            avail = sensorlog.available(self._session.link)
            return {"ok": True, "sensors": [{"name": x.name, "label": x.label, "unit": x.unit,
                                             "basic": x.name in j1979.BASIC} for x in avail]}
        return self._run(go)

    def record_start(self, names: List[str], seconds: Optional[float] = None) -> Dict[str, Any]:
        """Start recording in the background; record_state() tells how far it is."""
        from ... import sensorlog

        if not self._session:
            return {"ok": False, "error": "connect to a vehicle first"}
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "error": "busy: wait for the current operation to finish"}
        try:
            chosen = sensorlog.resolve(",".join(names), sensorlog.available(self._session.link))
        except Exception as e:
            self._lock.release()
            return {"ok": False, "error": str(e) if isinstance(e, EXPECTED) else _crash(e)}
        out = sensorlog.default_path(self._vehicle)
        stop = threading.Event()
        rec: Dict[str, Any] = {"stop": stop, "path": str(out), "running": True, "text": "starting"}

        def progress(text: str) -> None:
            rec["text"] = text.replace(" (Ctrl+C to stop)", "")

        def work() -> None:
            try:
                rec["result"] = sensorlog.record(self._session.link, chosen, out, seconds,
                                                 progress=progress, stop=stop)
            except Exception as e:
                rec["error"] = str(e) if isinstance(e, EXPECTED) else _crash(e)
            finally:
                rec["running"] = False
                self._lock.release()

        self._rec = rec
        rec["thread"] = threading.Thread(target=work, name="obdmind-record", daemon=True)
        rec["thread"].start()
        return {"ok": True, "path": str(out), "sensors": [x.name for x in chosen]}

    def record_stop(self) -> Dict[str, Any]:
        if self._rec.get("stop"):
            self._rec["stop"].set()
        return {"ok": True}

    def record_state(self) -> Dict[str, Any]:
        r = self._rec
        return {"running": bool(r.get("running")), "text": r.get("text", ""), "path": r.get("path", ""),
                "result": r.get("result"), "error": r.get("error")}

    def open_folder(self, path: str) -> Dict[str, Any]:
        """Show a file (or folder) in Explorer / Finder / the file manager. Only inside my-data."""
        from ... import paths

        root = paths.my_data().resolve()
        root.mkdir(parents=True, exist_ok=True)
        p = pathlib.Path(path).resolve() if path else root
        if root != p and root not in p.parents:
            return {"ok": False, "error": "only files in my-data"}
        if sys.platform == "win32":
            subprocess.Popen(["explorer", "/select,", str(p)] if p.is_file() else ["explorer", str(p)])
        elif sys.platform == "darwin":
            subprocess.Popen(["open", "-R", str(p)] if p.is_file() else ["open", str(p)])
        else:
            subprocess.Popen(["xdg-open", str(p.parent if p.is_file() else p)])
        return {"ok": True}

    # -- clear codes ------------------------------------------------------------------------
    def clear_plan(self, modules: Optional[List[str]] = None, generic: Optional[bool] = None) -> Dict[str, Any]:
        """Make the plan that clears the codes (nothing is sent) and show it. modules: the
        profile's modules to clear (None: all); generic: also the OBD-II clear (mode 04)."""
        def go() -> Dict[str, Any]:
            s = self._session
            enet = s.link.name.startswith(("hsfz", "doip", "enet"))
            use_generic = (not enet) if generic is None else bool(generic) and not enet
            prof_modules = [m.name for m in (s.profile.modules if s.profile else [])]
            chosen = None if modules is None else [m for m in modules if m in prof_modules]
            if chosen == [] and not use_generic:
                return {"ok": False, "error": "nothing chosen to clear"}
            plan = s.plan_clear_dtcs(chosen if chosen is not None else None, use_generic, "obdmind ui")
            if chosen == []:                                      # only the generic clear
                plan.steps = [x for x in plan.steps if x.addr == "obd"]
                plan.save()
            r = self._show(plan)
            r.update(modules=prof_modules, chosen=chosen if chosen is not None else prof_modules,
                     generic=use_generic, generic_possible=not enet)
            return r
        return self._run(go)

    def _show(self, plan: Any) -> Dict[str, Any]:
        """Remember a plan as shown in this window (only those can run) and describe it."""
        from ...safety import is_read_only

        self._shown_plans[plan.id] = plan
        steps = [{"module": s.addr, "request": s.request, "description": s.description,
                  "change": not is_read_only(s.request_bytes())} for s in plan.steps]
        return {"ok": True, "id": plan.id, "title": plan.title, "vehicle": plan.vehicle,
                "verified": plan.verified, "notes": plan.notes, "steps": steps,
                "changes": len(plan.changes())}

    # -- service reminder -------------------------------------------------------------------
    def service_info(self) -> Dict[str, Any]:
        """What the reset needs (its values, with defaults) and the service values the vehicle has now."""
        def go() -> Dict[str, Any]:
            from ... import features, profiles

            prof = self._session.profile
            if not prof or not prof.service.get("reset"):
                have = sorted({p.name for p in profiles.all_profiles().values() if p.service.get("reset")})
                return {"ok": True, "available": False, "vehicles": have,
                        "vehicle": self._vehicle, "profile": prof.id if prof else ""}
            params = []
            for name, help_text in features.service_reset_params(prof).items():
                params.append({"name": name, "help": help_text, "default": _default(name)})
            status = {}
            if prof.service.get("status"):
                self._say("reading the service values")
                status = self._session.service_status()
            return {"ok": True, "available": True, "params": params, "status": status,
                    "profile": prof.id, "vehicle": prof.name}
        return self._run(go)

    def service_plan(self, values: Dict[str, Any]) -> Dict[str, Any]:
        """Make the reset plan from the form's values (nothing is sent) and show it."""
        def go() -> Dict[str, Any]:
            from ... import features

            prof = self._session.profile
            if not prof or not prof.service.get("reset"):
                return {"ok": False, "error": "no service-reset recipe for this vehicle"}
            params: Dict[str, Any] = {}
            for name in features.service_reset_params(prof):
                params[name] = _value(name, (values or {}).get(name))
            return self._show(self._session.plan_service_reset(params, "obdmind ui"))
        return self._run(go)

    # -- send to the developer --------------------------------------------------------------
    def share_options(self) -> Dict[str, Any]:
        """What can be sent: the newest vehicle scan, and the plans that were run."""
        from ... import share

        scans = share._captures("scan")
        plans = [{"id": p.id, "title": p.title, "vehicle": p.vehicle, "ran_at": p.ran_at or "",
                  "ok": bool(p.results) and all(r.get("ok") for r in p.results)}
                 for p in share._plans_run()[:20]]
        return {"ok": True, "scan": scans[0].name if scans else "", "plans": plans}

    def share_make(self, what: str, plan_id: str = "", note: str = "") -> Dict[str, Any]:
        """Make the zip to email the developer (nothing is sent): a vehicle scan or a recipe."""
        def go() -> Dict[str, Any]:
            from ... import share

            r = share.vehicle(None, note or "") if what == "vehicle" else share.recipe(plan_id or None, note or "")
            return {"ok": True, "path": r["path"], "email": share.DEV_EMAIL,
                    "message": share.message(pathlib.Path(r["path"]), r["readme"])}
        return self._run(go, need_session=False)

    def run_plan(self, plan_id: str, typed: str) -> Dict[str, Any]:
        """Send a plan this window has shown, after the person typed yes in the dialog."""
        def go() -> Dict[str, Any]:
            from ...plans import approve, run_plan

            if (typed or "").strip().lower() != "yes":
                return {"ok": False, "error": "not confirmed: type yes to send"}
            plan = self._shown_plans.pop(plan_id, None)
            if plan is None:
                return {"ok": False, "error": "that plan was not shown in this window; make it again"}
            approve(plan, f"{getpass.getuser()} (obdmind ui)")
            plan.save()
            self._say("sending")
            results = run_plan(plan, self._session.link, allow_unverified=True)  # the dialog showed the warning
            plan.save()
            ok = bool(results) and all(r["ok"] for r in results)
            return {"ok": ok, "results": results, "id": plan.id, "verified": plan.verified,
                    "error": "" if ok else "the vehicle refused a step (see the results)"}
        return self._run(go)


def _default(name: str) -> Any:
    """A sensible first value for a service-reset parameter: a year from today, a usual interval."""
    import datetime

    if name == "date":
        d = datetime.date.today()
        try:
            return d.replace(year=d.year + 1).isoformat()
        except ValueError:                                   # 29 February
            return d.replace(year=d.year + 1, day=28).isoformat()
    return {"mi": 6000, "km": 10000}.get(name, "")


def _value(name: str, raw: Any) -> Any:
    """Check one value from the form: a date (YYYY-MM-DD, or MM-DD-YYYY as on a US dashboard), or
    a whole distance."""
    import datetime

    text = str(raw if raw is not None else "").strip()
    if not text:
        raise ValueError(f"{name}: needs a value")
    if name == "date":
        t = text.replace("/", "-")
        for fmt in ("%Y-%m-%d", "%m-%d-%Y"):
            try:
                return datetime.datetime.strptime(t, fmt).date().isoformat()
            except ValueError:
                pass
        raise ValueError("date: type it like 2027-12-04 (or 12-04-2027)")
    if name in ("mi", "km"):
        t = text.replace(",", "")
        if not t.isdigit() or int(t) <= 0:
            raise ValueError(f"distance: a whole number of {'miles' if name == 'mi' else 'km'}, e.g. 6000")
        return int(t)
    return int(text) if text.isdigit() else text


def _adapter_text(link: Any) -> str:
    a = getattr(link, "adapter", None)
    if isinstance(a, dict):
        return " ".join(x for x in (a.get("name") or a.get("device"), a.get("version")) if x) or link.name
    return str(a or link.name)


def _slug(text: str) -> str:
    import re

    return re.sub(r"[^a-z0-9]+", "-", (text or "vehicle").lower()).strip("-")[:60] or "vehicle"


def run(debug: bool = False, browser: bool = False) -> int:
    api = Api()
    webview = None
    if not browser:
        try:
            import webview
        except ImportError:
            print('The OBDMind window needs pywebview (pip install "obdmind[ui]"); opening your browser instead.')
    if webview is None:
        from .server import serve

        return serve(api)

    window = webview.create_window("OBDMind", html=PAGE.read_text(encoding="utf-8"), js_api=api,
                                   width=1180, height=800, min_size=(900, 600))

    def save_dialog(suggested: str) -> Optional[str]:
        p = pathlib.Path(suggested)
        p.parent.mkdir(parents=True, exist_ok=True)
        got = window.create_file_dialog(webview.FileDialog.SAVE, directory=str(p.parent),
                                        save_filename=p.name, file_types=("HTML report (*.html)",))
        if not got:
            return None
        return got if isinstance(got, str) else got[0]

    api.save_dialog = save_dialog
    window.events.closed += api.close
    try:
        webview.start(debug=debug)
    except Exception as e:                       # no GUI toolkit (Linux without GTK/Qt)
        print(f"The window could not open ({e}); opening your browser instead.")
        from .server import serve

        return serve(Api())
    return 0


__all__ = ["Api", "METHODS", "run"]
