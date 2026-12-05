"""Files a person can email to the developer, made into one zip in my-data/to-send/:

  vehicle   a scan of a vehicle: its modules, addresses, identification, codes, and the draft
            profile written from it, so the shipped profiles can name and cover more vehicles
  recipe    a plan that was run (clear codes, service reset) with its result, and the person's
            own profile it came from: how a vehicle was made to accept a change
  crash     see crash.py

Nothing is sent automatically. Every zip holds a README saying what is in it; the text files are
cleaned first (scrub): VIN serial hidden, home folder and user name replaced.
"""

from __future__ import annotations

import datetime
import getpass
import json
import os
import pathlib
import re
import sys
from typing import Any, Dict, List, Optional

from . import paths
from .errors import ObdMindError

DEV_EMAIL = "endurodave.dev@gmail.com"

CONSENT = ("By sending it, you agree that what it shows about the vehicle may be added to OBDMind's\n"
           "vehicle profiles, which are public domain (CC0 1.0), so every user benefits.")

_VIN = re.compile(r"\b([A-HJ-NPR-Z0-9]{11})[A-HJ-NPR-Z0-9]{6}\b")


def scrub(text: str) -> str:
    """Hide VIN serials, the home folder and the user name (Windows user names are often real names)."""
    text = _VIN.sub(lambda m: m.group(1) + "******", text)
    home = str(pathlib.Path.home())
    for form in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        text = text.replace(form, "~")
    try:
        user = getpass.getuser()
    except Exception:  # noqa: BLE001
        user = ""
    if len(user) >= 3:
        text = re.sub(rf"\b{re.escape(user)}\b", "user", text)
    return text


def write_zip(kind: str, files: Dict[str, str]) -> pathlib.Path:
    """Write the zip into my-data/to-send/, every file scrubbed."""
    import zipfile

    out = paths.to_send_dir()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"obdmind-{kind}-{datetime.datetime.now():%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, scrub(text))
    return path


def show_in_explorer(path: pathlib.Path) -> None:
    """Open File Explorer with the file selected, when someone is at the keyboard (Windows)."""
    if os.name == "nt" and sys.stdin is not None and sys.stdin.isatty() and not os.environ.get("OBDMIND_NO_EXPLORER"):
        import subprocess

        subprocess.Popen(["explorer", f"/select,{path}"])


def _readme(title: str, contents: List[str], note: str) -> str:
    lines = [f"OBDMind: {title}, {datetime.datetime.now():%Y-%m-%d %H:%M}.", "",
             f"Please email this zip to {DEV_EMAIL}.", "", "It holds:"]
    lines += [f"  - {c}" for c in contents]
    lines += ["", "It does not hold your full VIN (the last 6 characters are hidden), your name, or any",
              "other file from your computer.", "", CONSENT]
    if note:
        lines += ["", f"Your note: {note}"]
    return "\n".join(lines) + "\n"


def message(path: pathlib.Path, readme: str) -> str:
    body = readme.split("It holds:", 1)[1] if "It holds:" in readme else ""
    return (f"Saved as one file:\n  {path}\n\nTo send it, email that file to {DEV_EMAIL}. Nothing has "
            f"been sent: you decide.\n\nIt holds:{body}")


# -- vehicle ---------------------------------------------------------------------------------------
def _captures(kind: str) -> List[pathlib.Path]:
    """Newest first; kind 'scan' or 'read'."""
    folder = paths.captures_dir()
    files = sorted(folder.glob("*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    out = []
    for f in files:
        try:
            cap = json.loads(f.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if (cap.get("kind") == "profile-read") == (kind == "read"):
            out.append(f)
    return out


def vehicle(capture: Optional[str] = None, note: str = "") -> Dict[str, Any]:
    """Zip a scan capture (default: the newest) with the draft profile written from it."""
    from . import discovery

    if capture:
        cpath = pathlib.Path(capture)
        if not cpath.is_file():
            cpath = paths.captures_dir() / capture
    else:
        scans = _captures("scan")
        if not scans:
            raise ObdMindError("no vehicle scan yet: scan the vehicle first (menu 4, or "
                               "obdmind --link mx:auto scan), then share it")
        cpath = scans[0]
    if not cpath.is_file():
        raise ObdMindError(f"no capture '{capture}'")
    cap = json.loads(cpath.read_text(encoding="utf-8"))
    files = {f"capture/{cpath.name}": cpath.read_text(encoding="utf-8")}
    contents = [f"capture/{cpath.name}: what the scan saw: the vehicle's make, model and year, each module's "
                "address, identification (part numbers, software versions) and trouble codes, the "
                "standard OBD-II data, and the adapter's name and versions"]
    if cap.get("kind") != "profile-read" and cap.get("vehicle"):
        prof = discovery.draft_profile(cap)
        ppath = paths.home() / "profiles" / str(prof.get("make") or "unknown") / f"{prof['id']}.yaml"
        if ppath.is_file():
            files[f"profile/{ppath.name}"] = ppath.read_text(encoding="utf-8")
            contents.append(f"profile/{ppath.name}: the vehicle profile written from that scan "
                            "(with your edits, if you made any)")
    if note:
        files["note.txt"] = note + "\n"
        contents.append("note.txt: your note")
    readme = _readme("a vehicle scan to improve the vehicle profiles", contents, note)
    files["README.txt"] = readme
    path = write_zip("vehicle", files)
    return {"path": str(path), "capture": str(cpath), "readme": readme}


# -- recipe ----------------------------------------------------------------------------------------
def _ran_from_audit(plan_id: str) -> Optional[Dict[str, Any]]:
    """Results of a plan run before plans kept them (the audit log has them)."""
    from .safety import default_audit_path

    path = default_audit_path()
    if not path.is_file():
        return None
    found = None
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            rec = json.loads(line)
        except ValueError:
            continue
        if rec.get("event") == "plan-end" and rec.get("plan") == plan_id:
            found = {"results": rec.get("results") or [], "ran_at": rec.get("t")}
    return found


def _own_profile_files(profile_id: str) -> List[pathlib.Path]:
    """The person's own profile files behind this profile (theirs, not shipped), following extends."""
    from . import profiles

    own_dirs = [paths.home() / "profiles"]
    if os.environ.get("OBDMIND_PROFILES"):
        own_dirs.append(pathlib.Path(os.environ["OBDMIND_PROFILES"]))
    out: List[pathlib.Path] = []
    seen = set()
    pid: Optional[str] = profile_id
    while pid and pid not in seen:
        seen.add(pid)
        try:
            prof = profiles.get(pid)
        except Exception:  # noqa: BLE001 - a profile id that no longer exists
            break
        path = pathlib.Path(prof.path).resolve()
        if any(d.resolve() in path.parents for d in own_dirs if d.is_dir()):
            out.append(path)
        try:
            pid = profiles._read(path).get("extends")
        except Exception:  # noqa: BLE001
            break
    return out


def _plans_run() -> List[Any]:
    from .plans import Plan, plans_dir

    folder = plans_dir()
    files = sorted(folder.glob("plan-*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    out = []
    for f in files:
        plan = Plan.load(str(f))
        if plan.results is None:
            ran = _ran_from_audit(plan.id)
            if ran:
                plan.results, plan.ran_at = ran["results"], ran["ran_at"]
        if plan.results is not None:
            out.append(plan)
    return out


def recipe(plan_id: Optional[str] = None, note: str = "") -> Dict[str, Any]:
    """Zip a plan that was run (default: the newest), its result, and the person's own profile."""
    from .plans import Plan

    if plan_id:
        plan = Plan.load(plan_id)
        if plan.results is None:
            ran = _ran_from_audit(plan.id)
            if not ran:
                raise ObdMindError(f"plan {plan.id} was not run yet: run it first (obdmind --link <link> "
                                   f"plan run {plan.id}), then share it")
            plan.results, plan.ran_at = ran["results"], ran["ran_at"]
    else:
        run = _plans_run()
        if not run:
            raise ObdMindError("no plan has been run yet: a recipe is shared after it was tried on the "
                               "vehicle (obdmind clear / obdmind service plan, then obdmind plan run)")
        plan = run[0]
    ok = bool(plan.results) and all(r.get("ok") for r in plan.results)
    lines = [plan.describe(), "", f"Run at {plan.ran_at or '?'}: {'every step OK' if ok else 'not every step OK'}"]
    for r in plan.results or []:
        lines.append(f"  step {r.get('step')}: {'OK' if r.get('ok') else 'FAILED'} {r.get('answer', '')} "
                     f"{r.get('nrc', '')} {r.get('error', '')}".rstrip())
    files = {"plan.json": json.dumps(plan.to_dict(), indent=2), "result.txt": "\n".join(lines) + "\n"}
    contents = ["result.txt: the plan (every request sent, to which module) and the vehicle's answer to "
                "each step", "plan.json: the same, as data"]
    for p in _own_profile_files(plan.profile) if plan.profile else []:
        files[f"profile/{p.name}"] = p.read_text(encoding="utf-8")
        contents.append(f"profile/{p.name}: your own vehicle profile, where the recipe came from")
    if note:
        files["note.txt"] = note + "\n"
        contents.append("note.txt: your note (what happened on the vehicle)")
    readme = _readme(f"a recipe that was tried: {plan.title}", contents, note)
    files["README.txt"] = readme
    path = write_zip("recipe", files)
    return {"path": str(path), "plan": plan.id, "ok": ok, "readme": readme}
