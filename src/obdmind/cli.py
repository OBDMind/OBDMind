"""OBDMind command line.

    obdmind --link mx:auto identify
    obdmind --link mx:auto dtc
    obdmind --link enet:auto --profile bmw-motorrad-r1250gs service status
    obdmind --profile bmw-motorrad-r1250gs service plan date=2027-06-01 km=10000
    obdmind --link enet:auto plan run [<plan-id>]        (shows every byte, asks you to type yes)
    obdmind mcp                                          (MCP server for AI agents, stdio)
"""

from __future__ import annotations

import argparse
import dataclasses
import getpass
import os
import pathlib
import json
import sys
from typing import Any, Dict, List, Optional, Sequence

from . import __version__, profiles, units
from .api import Session
from .errors import ObdMindError
from .plans import Plan, approve, run_plan


def _print(obj: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(obj, indent=2, default=str))
        return
    if isinstance(obj, dict):
        for k, v in obj.items():
            if isinstance(v, (dict, list)):
                print(f"{k}:")
                print("  " + json.dumps(v, indent=2, default=str).replace("\n", "\n  "))
            else:
                print(f"{k}: {v}")
    elif isinstance(obj, list):
        for x in obj:
            print(x)
    else:
        print(obj)


def _print_dtcs(report: Dict[str, Any]) -> None:
    for mod, r in report["modules"].items():
        if not r.get("ok"):
            print(f"{mod:20s} {r.get('error')}")
            continue
        codes = r.get("dtcs", [])
        print(f"{mod:20s} {len(codes)} code(s)")
        for d in codes:
            _print_code(d)
    print(f"total: {report['total']}")


def _print_code(d: Dict[str, Any], indent: str = "    ") -> None:
    """One code: what it means, its state, what its form says."""
    status = f"status 0x{d['status']:02X}" if d.get("status") is not None else ""
    print(f"{indent}{d['code']:12s} {d.get('description') or '(no description known)'}")
    sub = indent + " " * 13
    if d.get("state") or status:
        print(f"{sub}{d.get('state') or ''}{'  (' + status + ')' if status else ''}".rstrip())
    if d.get("failure_type"):
        print(f"{sub}failure type: {d['failure_type']}")
    extra = [x for x in (d.get("category"), d.get("description_source") and "text: " + d["description_source"]) if x]
    if extra:
        print(f"{sub}{'; '.join(extra)}")


def _finish_report(view: Any, a: argparse.Namespace) -> int:
    from .ui.report import write_report

    path = write_report(view, pathlib.Path(a.out) if a.out else None)
    if a.json:
        _print({"report": str(path), **view.to_dict()}, True)
    else:
        print(f"{view.title}: {view.modules_answered} modules answered, {view.total_codes} code(s)")
        print(f"report: {path}")
    if not a.no_open:
        import webbrowser

        webbrowser.open(path.resolve().as_uri())
    return 0


def _params(items: List[str]) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for it in items:
        k, _, v = it.partition("=")
        out[k] = int(v) if v.isdigit() else v
    return out


def _ensure_link(a: argparse.Namespace) -> None:
    """No --link and no OBDMIND_LINK: with a person at the keyboard, list the connected adapters
    and ask; otherwise (scripts, AI tools, --json) stop with a hint."""
    if a.link:
        return
    if not sys.stdin.isatty() or a.json:
        raise SystemExit("this command needs --link (e.g. --link mx:auto, --link enet:auto, --link sim:demo)")
    from .links import choose

    print("looking for adapters ...", file=sys.stderr)
    spec = choose.ask(choose.candidates())
    if not spec:
        raise SystemExit("no adapter chosen; nothing done")
    a.link = spec
    print(f"using {spec}  (skip this question next time: --link {spec}, or setx OBDMIND_LINK {spec})")


def _session(a: argparse.Namespace) -> Session:
    _ensure_link(a)
    return Session.open(a.link, a.profile, a.record, a.verbose)


def _log(s: Session, a: argparse.Namespace, st: Any) -> int:
    """obdmind log: list the supported sensors, or record the chosen ones to a CSV file."""
    from . import sensorlog

    st.say("identifying the vehicle")
    battery = s.link.battery_voltage()
    ident = s.identify()
    st.say("asking which sensors the vehicle supports")
    avail = sensorlog.available(s.link)
    if not avail:
        st.done()
        print("The vehicle reports no sensors OBDMind can read (generic OBD-II mode 01). Is the ignition on?")
        return 1
    if a.list:
        st.done()
        basic = {x.name for x in sensorlog.resolve("basic", avail)}
        if a.json:
            _print([dataclasses.asdict(x) for x in avail], True)
            return 0
        print(f"Sensors this vehicle supports ({len(avail)}); * = in the basic set (the default):")
        for x in avail:
            unit = units.show(1.0, x.unit)[1] if x.unit else ""
            print(f"  {'*' if x.name in basic else ' '} {x.name:22s} {x.label}{f' ({unit})' if unit else ''}"
                  f"{'' if x.ecu == avail[0].ecu else f'  [{x.ecu}]'}")
        print("\nRecord: obdmind --link <link> log rpm,speed,coolant --for 10m  (no names: the basic set)")
        return 0
    chosen = sensorlog.resolve(a.sensors, avail)
    duration = sensorlog._seconds(a.duration)
    every = sensorlog._seconds(a.every)
    out = pathlib.Path(a.out) if a.out else sensorlog.default_path(ident.get("description") or "vehicle")
    if battery is not None and battery < 12.2:
        st.say(f"note: battery {battery:.1f} V; with the engine off a long recording drains it")
    st.say(f"recording {len(chosen)} sensors to {out}")
    st.say(f"  {', '.join(x.name for x in chosen)}")
    r = sensorlog.record(s.link, chosen, out, duration, every, progress=st.status)
    st.done()
    if a.json:
        _print(r, True)
    else:
        print(f"{r['rows']} rows in {r['seconds']} s ({r['why']}): {r['path']}")
    return 0 if r["rows"] else 1


def _confirm_and_run(plan: Plan, a: argparse.Namespace) -> int:
    _ensure_link(a)                     # pick the adapter before the plan is shown and confirmed
    print(plan.describe())
    if not plan.changes():
        print("This plan changes nothing.")
    if not plan.verified:
        print("\nWARNING: this recipe has not been confirmed on a real vehicle of this type yet. The "
              "vehicle may refuse it (then nothing changes), or it may change the wrong value.")
    n = len(plan.changes())
    if not sys.stdin.isatty():
        # The answer must come from a person at the keyboard: an answer piped in by a script or an
        # AI tool (echo yes | obdmind plan run) is refused, not only an empty one.
        print("\nNot sent: 'plan run' needs a person at the keyboard. Run it yourself in a Command "
              "Prompt or terminal window; answers piped in by a script or an AI tool are not accepted.")
        return 1
    try:
        answer = input(f"\nSend {'this change' if n == 1 else f'these {n} changes'} to the vehicle? "
                       "Type yes: ").strip().lower()
    except EOFError:   # no keyboard (e.g. started by an AI tool): never counts as a yes
        answer = ""
    if answer != "yes":
        print("Not confirmed; nothing sent.")
        return 1
    approve(plan, getpass.getuser())
    plan.save()
    with _session(a) as s:
        results = run_plan(plan, s.link, allow_unverified=True)   # the person saw the warning above
    plan.save()                                                   # keeps the answers, for sharing
    for r in results:
        print(f"  step {r['step']}: {'OK' if r['ok'] else 'FAILED'} {r.get('answer', '')} "
              f"{r.get('nrc', '')} {r.get('error', '')}")
    ok = bool(results) and all(r["ok"] for r in results)
    if ok and not plan.verified:
        print(f"\nThis recipe was not confirmed on this vehicle before. If the change shows on the vehicle "
              f"(light off, code gone),\nplease send it so others get it too: obdmind share recipe {plan.id} "
              f"--note \"what you saw\"")
    return 0 if ok else 1


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="obdmind", description="OBDMind: vehicle diagnostics for people and AI agents.")
    p.add_argument("--version", action="version", version=f"obdmind {__version__}")
    p.add_argument("--link", default=os.environ.get("OBDMIND_LINK"), help="default $OBDMIND_LINK; mx:auto | mx:<port> | elm:<port>@38400 | enet:auto | enet:<ip>[:doip] | sim:demo | sim:<file>")
    p.add_argument("--profile", help="vehicle profile id (see 'obdmind profiles')")
    p.add_argument("--record", help="write every exchange to this .jsonl file, in my-data/recordings unless a folder is given "
                        "(replay with --link sim:<file>); it keeps the full VIN")
    p.add_argument("--offline", action="store_true",
                   help="never contact the online VIN decoder (NHTSA vPIC); also OBDMIND_OFFLINE=1")
    p.add_argument("--json", action="store_true", help="JSON output")
    p.add_argument("--verbose", action="store_true", help="show adapter traffic")
    p.add_argument("--units", choices=["us", "metric"],
                   help="units shown: us (miles, default) or metric (km); also OBDMIND_UNITS, or saved in the window's Settings")
    sub = p.add_subparsers(dest="cmd")      # no command: this help

    sub.add_parser("ports", help="list serial ports (the MX is a Bluetooth COM port)")
    sp = sub.add_parser("profiles", help="list vehicle profiles, or show one")
    sp.add_argument("id", nargs="?")
    sp.add_argument("--check", action="store_true", help="validate every profile (schema and consistency)")
    sp.add_argument("--make", help="only list profiles of this make")
    sub.add_parser("enet-discover", help="find BMW vehicles on an ENET cable")
    sub.add_parser("identify", help="read the VIN, decode it and suggest a profile")
    sp = sub.add_parser("vin", help="decode a VIN (no vehicle needed): year, model, engine, matching profiles")
    sp.add_argument("vin")
    sub.add_parser("modules", help="find modules by scanning the profile's address range")
    sp = sub.add_parser("ident", help="identification of one module")
    sp.add_argument("module")
    sp = sub.add_parser("scan", help="no profile needed: find every module, read identification and "
                                     "codes, write a capture and a draft profile (read-only)")
    sp.add_argument("--make", help="force the make (gm, ford, toyota, ...) instead of taking it from the VIN")
    sp.add_argument("--deep", action="store_true", help="also try the GM, Chrysler and 29-bit ranges")
    sp.add_argument("--no-write", action="store_true", help="print only; write no files")
    sp.add_argument("--keep-vin", action="store_true", help="keep the full VIN in the capture (default: serial hidden)")
    sp = sub.add_parser("codes", help="explain trouble codes (no vehicle needed), or note what one means")
    sp.add_argument("code", nargs="+", help="e.g. P0420, P0202-67, B3109; with --add: the code")
    sp.add_argument("--make", default="", help="bmw, gm, ... (for manufacturer codes)")
    sp.add_argument("--module", default="", help="profile module name (manufacturer codes differ per module)")
    sp.add_argument("--add", metavar="TEXT", help="save TEXT as this code's meaning in your own table "
                    "(~/.obdmind/profiles/<make>/codes.yaml)")
    sp.add_argument("--note", default="", help="with --add: how you found out")
    sp = sub.add_parser("report", help="read every module's codes and write an HTML report, then open it "
                        "(read-only)")
    sp.add_argument("--from", dest="from_file", metavar="CAPTURE",
                    help="make the report from a saved scan capture (.json); no vehicle needed")
    sp.add_argument("--scan", action="store_true", help="scan every address even when a profile matches")
    sp.add_argument("--out", help="report file (default: <vehicle>-<time>.html in my-data/reports)")
    sp.add_argument("--no-open", action="store_true", help="do not open the report in the browser")
    sp.add_argument("--keep-vin", action="store_true", help="show the full VIN (default: serial hidden)")
    sp = sub.add_parser("dtc", help="read trouble codes from all modules")
    sp.add_argument("--modules", help="comma list of profile module names")
    sp.add_argument("--no-generic", action="store_true", help="skip generic OBD-II")
    sp = sub.add_parser("did", help="read one data identifier (UDS 22)")
    sp.add_argument("module", help="profile module name or address (bmw:12, can:7E0)")
    sp.add_argument("did", help="hex, e.g. F190")
    sp = sub.add_parser("read", help="send any read-only request")
    sp.add_argument("module")
    sp.add_argument("request", help="hex, e.g. '19 02 FF'")

    sp = sub.add_parser("service", help="service reminder")
    ssub = sp.add_subparsers(dest="action", required=True)
    ssub.add_parser("status", help="read the service data the profile knows")
    pp = ssub.add_parser("plan", help="make a reset plan (nothing is sent)")
    pp.add_argument("params", nargs="*", help="name=value, e.g. date=2027-06-01 km=10000")

    sp = sub.add_parser("clear", help="make a plan that clears trouble codes (nothing is sent)")
    sp.add_argument("--modules")
    sp.add_argument("--no-generic", action="store_true")

    sp = sub.add_parser("plan", help="show or run a plan")
    psub = sp.add_subparsers(dest="action", required=True)
    pp = psub.add_parser("show")
    pp.add_argument("plan", help="plan id or file")
    pp = psub.add_parser("run", help="show the plan, ask for confirmation (type yes), send it")
    pp.add_argument("plan", nargs="?", help="plan id or file (default: the newest plan not run yet)")
    pp.add_argument("--allow-unverified", action="store_true", help=argparse.SUPPRESS)  # no longer needed

    sp = sub.add_parser("log", help="record sensors to a CSV file with time stamps, for a set time or "
                                    "until Ctrl+C (read-only)")
    sp.add_argument("sensors", nargs="?", default="",
                    help="comma list of sensor names or PIDs, e.g. rpm,speed,coolant or 0C,5C "
                         "(default: the basic set; 'all': every supported sensor)")
    sp.add_argument("--for", dest="duration", help="how long: 90s, 10m, 1h (default: until Ctrl+C)")
    sp.add_argument("--every", help="time between rows, e.g. 1s (default: as fast as the vehicle answers)")
    sp.add_argument("--list", action="store_true", help="list the sensors this vehicle supports, then stop")
    sp.add_argument("--out", help="CSV file (default: <vehicle>-<time>.csv in my-data/logs)")

    sp = sub.add_parser("share", help="make one zip to email the developer: a vehicle scan, or a recipe "
                                      "that was tried (nothing is sent)")
    shsub = sp.add_subparsers(dest="what", required=True)
    pp = shsub.add_parser("vehicle", help="the newest scan (or the capture named) and its draft profile")
    pp.add_argument("capture", nargs="?", help="capture file or name in my-data/captures (default: newest scan)")
    pp.add_argument("--note", default="", help="a line about the vehicle or what you found")
    pp = shsub.add_parser("recipe", help="a plan that was run, its result, and your own profile it came from")
    pp.add_argument("plan", nargs="?", help="plan id or file (default: the newest plan that was run)")
    pp.add_argument("--note", default="", help="what happened on the vehicle (e.g. 'service light went off')")

    sp = sub.add_parser("catalog", help="identifier catalogues from private manufacturer data")
    csub = sp.add_subparsers(dest="action", required=True)
    cp = csub.add_parser("list")
    cp.add_argument("name", nargs="?")
    cp.add_argument("--make", default="bmw")
    cp = csub.add_parser("compare", help="read every catalogue identifier from a module")
    cp.add_argument("module")
    cp.add_argument("names", help="comma list, e.g. MRBMSMP1,mevd172")

    sub.add_parser("mcp", help="run the MCP server (stdio) so AI agents can use obdmind")
    sp = sub.add_parser("ui", help="open the OBDMind window: read, scan and clear codes, service reset, record sensors, "
                                        "send to the developer")
    sp.add_argument("--browser", action="store_true", help="open it in the default browser instead of a window")
    sp.add_argument("--debug", action="store_true", help="allow the browser developer tools")
    return p


def main(argv: Optional[Sequence[str]] = None) -> int:
    a = build_parser().parse_args(argv)
    if a.units:
        os.environ["OBDMIND_UNITS"] = a.units
    if a.offline:
        os.environ["OBDMIND_OFFLINE"] = "1"
    try:
        return _dispatch(a)
    except (ObdMindError, FileNotFoundError, PermissionError, KeyError, ValueError) as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # noqa: BLE001 - a bug in OBDMind: keep what is needed to fix it
        from . import crash

        return crash.handle(exc, argv)


def _dispatch(a: argparse.Namespace) -> int:
    if a.cmd is None:
        build_parser().print_help()
        print()
        print("Buttons instead of commands: obdmind ui (on Windows, double-click obdmind.bat).")
        return 0
    if a.cmd == "report" and a.from_file:
        from .ui import model

        cap = json.loads(pathlib.Path(a.from_file).read_text(encoding="utf-8"))
        return _finish_report(model.from_capture(cap, a.keep_vin), a)
    if a.cmd == "codes":
        from . import codes as codesmod
        from .protocols.dtc import Dtc

        if a.add:
            if not a.make:
                print("--add needs --make (bmw, gm, ...)")
                return 2
            f = codesmod.add_user_code(a.make, a.code[0], a.add, a.module, a.note)
            print(f"saved in {f}; share it by adding it to profiles/{a.make.lower()}/codes.yaml in a pull request")
            return 0
        out = []
        for c in a.code:
            d = Dtc(c.upper(), c.upper().replace("-", ""), "", module=a.module)
            codesmod.annotate([d], a.make.lower())
            out.append(d.to_dict())
        if a.json:
            _print(out, True)
        else:
            for d in out:
                _print_code(d, "")
        return 0
    if a.cmd == "vin":
        from . import vin as vinmod

        d = vinmod.decode(a.vin)
        d["description"] = vinmod.describe(d)
        d["matching_profiles"] = [p.id for p in profiles.for_vin(d["vin"], d)]
        _print(d, a.json)
        return 0
    if a.cmd == "ports":
        from serial.tools import list_ports

        for port in list_ports.comports():
            print(f"{port.device:8s} {port.description}")
        return 0
    if a.cmd == "profiles":
        if a.check:
            from .validate import check_all

            problems = check_all()
            for where, errs in problems.items():
                print(where)
                for e in errs:
                    print(f"    {e}")
            n = len(profiles.all_profiles()) if not any(k != "(setup)" for k in problems) else None
            print(f"{n} profiles OK" if n is not None else f"{len(problems)} file(s) with problems")
            return 0 if n is not None else 1
        if a.id:
            _print(profiles.get(a.id).summary(), a.json)
        else:
            for p in sorted(profiles.all_profiles().values(), key=lambda p: (p.make, p.id)):
                if a.make and p.make != a.make:
                    continue
                print(f"{p.id:40s} {p.name}{'' if p.verified else '  (unverified)'}")
        return 0
    if a.cmd == "enet-discover":
        from .links.enet import discover

        _print(discover(), a.json)
        return 0
    if a.cmd == "ui":
        from .ui.app import run as run_ui

        return run_ui(debug=a.debug, browser=a.browser)
    if a.cmd == "mcp":
        from .mcp_server import main as mcp_main

        return mcp_main(a.link, a.profile)
    if a.cmd == "service" and a.action == "plan":
        plan = Session(_NullLink(), profiles.get(_need(a.profile))).plan_service_reset(_params(a.params), "cli")
        print(plan.describe())
        print(f"\nSaved as plan {plan.id}. Review it, then: obdmind --link <link> plan run")
        return 0
    if a.cmd == "clear":
        prof = profiles.get(a.profile) if a.profile else None
        mods = a.modules.split(",") if a.modules else None
        plan = Session(_NullLink(), prof).plan_clear_dtcs(mods, not a.no_generic, "cli")
        print(plan.describe())
        print(f"\nSaved as plan {plan.id}. Review it, then: obdmind --link <link> plan run")
        return 0
    if a.cmd == "share":
        from . import share

        r = share.vehicle(a.capture, a.note) if a.what == "vehicle" else share.recipe(a.plan, a.note)
        print(share.message(pathlib.Path(r["path"]), r["readme"]))
        share.show_in_explorer(pathlib.Path(r["path"]))
        return 0
    if a.cmd == "plan":
        if a.plan:
            plan = Plan.load(a.plan)
        else:
            from .plans import newest_unrun

            plan = newest_unrun()
            if not plan:
                print("No plan waiting to be run (make one with 'obdmind clear' or 'obdmind service plan').")
                return 1
        if a.action == "show":
            print(plan.describe())
            return 0
        return _confirm_and_run(plan, a)
    if a.cmd == "catalog" and a.action == "list":
        from .catalog import sgbd

        if not a.name:
            _print(sgbd.available(a.make), a.json)
            return 0
        cat = sgbd.load_catalog(a.name, a.make)
        print(f"{cat['source']}: {cat['ecu']} - {len(cat['dids'])} readable identifiers")
        for e in cat["dids"]:
            print(f"  {e['did']:04X}  {e['name']}")
        return 0

    from .ui.console import Status

    _ensure_link(a)
    st = Status(f"connecting to {a.link}", quiet=a.json)
    say = None if a.json else st.say
    with st, _session(a) as s:
        if a.cmd == "log":
            return _log(s, a, st)
        if a.cmd == "report":
            view = s.read_view(a.scan, a.keep_vin, progress=say)
            st.done()
            return _finish_report(view, a)
        if a.cmd == "identify":
            st.say("reading the VIN")
            r = s.identify()
            st.done()
            _print(r, a.json)
        elif a.cmd == "scan":
            r = s.scan_vehicle(a.make, a.deep, not a.no_write, a.keep_vin, progress=say)
            st.done()
            if a.json:
                _print({"files": r["files"], "capture": r["capture"]}, True)
            else:
                print()
                print("\n".join(r["summary"]))
                for k, v in r["files"].items():
                    print(f"{k}: {v}")
                if r["files"].get("profile"):
                    print("Next runs pick this profile from the VIN (obdmind dtc).")
                if r["files"].get("capture"):
                    print("To help name this vehicle's modules for everyone, send the scan to the developer: "
                          "obdmind share vehicle.")
        elif a.cmd == "modules":
            st.say("looking for modules")
            r = s.discover_modules()
            st.done()
            _print(r, a.json)
        elif a.cmd == "ident":
            st.say(f"reading {a.module}")
            r = s.module_ident(a.module)
            st.done()
            _print(r, a.json)
        elif a.cmd == "dtc":
            if not s.profile:
                st.say("identifying the vehicle")
                s.identify()
            st.say(f"reading codes{f' with profile {s.profile.id}' if s.profile else ''}")
            report = s.scan_dtcs(a.modules.split(",") if a.modules else None, not a.no_generic, progress=say)
            st.done()
            _print(report, True) if a.json else _print_dtcs(report)
        elif a.cmd == "did":
            r = s.read_did(a.module, int(a.did, 16))
            st.done()
            _print(r, a.json)
        elif a.cmd == "read":
            r = s.send_read_request(a.module, a.request)
            st.done()
            _print(r, a.json)
        elif a.cmd == "service":
            st.say("reading service data")
            r = s.service_status()
            st.done()
            _print(r, a.json)
        elif a.cmd == "catalog":
            for name in a.names.split(","):
                st.say(f"reading catalogue {name.strip()} from {a.module}")
                r = s.compare_catalog(a.module, name.strip())
                st.done()
                if a.json:
                    _print(r, True)
                    continue
                print(f"{r['catalog']}: {r['answered_count']}/{r['total']} answered "
                      f"({r['rejected']} rejected, {r['no_reply']} no reply)")
                for key, v in r["answered"].items():
                    vals = "; ".join(f"{f['name']}={f.get('value', f.get('raw'))}" for f in v["fields"])
                    print(f"    {key:40s} {vals}")
    return 0


def _need(profile: Optional[str]) -> str:
    if not profile:
        raise SystemExit("this command needs --profile")
    return profile


class _NullLink:
    """Stands in for a link when only building a plan file: nothing can be sent."""
    name = "none"
    schemes = frozenset()

    def request(self, *a: Any, **k: Any) -> bytes:
        raise ObdMindError("no link: plans are only built here, not sent")

    def request_all(self, *a: Any, **k: Any) -> Dict[str, bytes]:
        raise ObdMindError("no link")

    def close(self) -> None:
        pass


if __name__ == "__main__":
    raise SystemExit(main())
