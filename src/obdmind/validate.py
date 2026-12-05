"""Check vehicle profiles: the JSON Schema (profiles/schema.json) plus what a schema cannot see.

    obdmind profiles --check          (also run by the test suite / CI on every shipped profile)

Schema checks need the optional jsonschema package (pip install "obdmind[dev]"); the other checks
always run.
"""

from __future__ import annotations

import json
import pathlib
from typing import Any, Dict, List, Optional, Tuple

from . import codec, paths, profiles
from .errors import ObdMindError
from .links.base import Address


def schema_path() -> Optional[pathlib.Path]:
    for d in [paths.REPO / "profiles", paths.PKG / "_profiles", *paths.profile_dirs()]:
        if (d / "schema.json").is_file():
            return d / "schema.json"
    return None


def _schema_errors(raw: Dict[str, Any], validator: Any) -> List[str]:
    out = []
    for e in sorted(validator.iter_errors(raw), key=lambda e: list(e.absolute_path)):
        where = "/".join(str(p) for p in e.absolute_path) or "(top)"
        out.append(f"{where}: {e.message}")
    return out


def check_file(path: pathlib.Path, validator: Any = None) -> List[str]:
    """Problems with one file on its own (parse + schema)."""
    try:
        raw = profiles._read(path)
    except (ObdMindError, ValueError) as exc:
        return [str(exc)]
    except Exception as exc:  # noqa: BLE001 - YAML syntax errors and the like
        return [f"cannot read: {exc}"]
    if validator is None:
        validator = make_validator()
    return _schema_errors(raw, validator) if validator else []


def make_validator() -> Any:
    try:
        import jsonschema
    except ImportError:
        return None
    sp = schema_path()
    if not sp:
        return None
    schema = json.loads(sp.read_text(encoding="utf-8"))
    return jsonschema.Draft202012Validator(schema)


def check_codes_file(path: pathlib.Path) -> List[str]:
    """A trouble-code table (codes.yaml): schema, duplicates, make matches the folder."""
    import yaml

    try:
        doc = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    except Exception as exc:  # noqa: BLE001
        return [f"cannot read: {exc}"]
    errs: List[str] = []
    sp = schema_path()
    try:
        import jsonschema

        if sp and (sp.parent / "codes.schema.json").is_file():
            schema = json.loads((sp.parent / "codes.schema.json").read_text(encoding="utf-8"))
            errs += _schema_errors(doc, jsonschema.Draft202012Validator(schema))
    except ImportError:
        pass
    if isinstance(doc, dict):
        if doc.get("make") and doc["make"] != path.parent.name:
            errs.append(f"make '{doc['make']}' but the file is in folder '{path.parent.name}'")
        keys = [(str(e.get("code", "")).upper(), e.get("module") or "") for e in doc.get("codes") or []
                if isinstance(e, dict)]
        dups = sorted({f"{c}{' (' + m + ')' if m else ''}" for c, m in keys if keys.count((c, m)) > 1})
        if dups:
            errs.append(f"duplicate codes: {', '.join(dups)}")
        if doc.get("make") == "generic":
            from .codes import _range_kind, parse

            for c, _ in keys:
                p = parse(c)
                if not p or _range_kind(p["letter"], p["d1"], p["d2"]) != "generic":
                    errs.append(f"{c} is not in an SAE-defined (generic) range")
    return errs


def _semantic(pid: str, raw: Dict[str, Any]) -> List[str]:
    """Checks on a resolved profile (after extends)."""
    out: List[str] = []
    names = [m.get("name") for m in raw.get("modules") or []]
    dups = sorted({n for n in names if names.count(n) > 1})
    if dups:
        out.append(f"duplicate module names: {', '.join(dups)}")
    for m in raw.get("modules") or []:
        if "address" not in m:
            out.append(f"module '{m.get('name')}' has no address (not in this profile or the one it extends)")
            continue
        try:
            Address.parse(str(m["address"]))
        except ValueError as exc:
            out.append(f"module '{m.get('name')}': {exc}")
    known = set(names)
    service = raw.get("service") or {}
    for s in service.get("status") or []:
        if s.get("module") not in known:
            out.append(f"service status '{s.get('name')}' uses unknown module '{s.get('module')}'")
    reset = service.get("reset") or {}
    declared = set((reset.get("params") or {}).keys())
    used: set = set()
    for i, st in enumerate(reset.get("steps") or [], 1):
        if st.get("module") not in known:
            out.append(f"service reset step {i} uses unknown module '{st.get('module')}'")
        try:
            used |= set(codec.template_params(str(st.get("request", ""))))
        except ValueError as exc:
            out.append(f"service reset step {i}: {exc}")
    if used - declared:
        out.append(f"service reset uses undeclared params: {', '.join(sorted(used - declared))}")
    if declared - used:
        out.append(f"service reset declares unused params: {', '.join(sorted(declared - used))}")
    return out


def check_all(dirs: Optional[List[pathlib.Path]] = None) -> Dict[str, List[str]]:
    """{file or profile id: [problems]} for every profile; empty when all is well."""
    problems: Dict[str, List[str]] = {}
    validator = make_validator()
    if validator is None:
        problems["(setup)"] = ["schema checks skipped: install jsonschema (pip install \"obdmind[dev]\")"]
    raws: Dict[str, Tuple[Dict[str, Any], pathlib.Path]] = {}
    for d in dirs or paths.profile_dirs():
        seen_here: Dict[str, pathlib.Path] = {}
        for p in sorted(d.rglob("*.y*ml")):
            rel_parts = p.relative_to(d).parts[:-1]
            if p.name == "codes.yaml":
                errs = check_codes_file(p)
                if errs:
                    problems[str(p)] = errs
                continue
            errs = check_file(p, validator) if validator else []
            if any(part.startswith("_") for part in rel_parts):  # templates: schema only
                if errs:
                    problems[str(p)] = errs
                continue
            try:
                raw = profiles._read(p)
            except Exception as exc:  # noqa: BLE001
                problems[str(p)] = [f"cannot read: {exc}"]
                continue
            pid = raw["id"]
            if pid in seen_here:
                errs.append(f"id '{pid}' also used by {seen_here[pid]}")
            seen_here[pid] = p
            raws.setdefault(pid, (raw, p))
            if errs:
                problems[str(p)] = errs
    plain = {i: r for i, (r, _) in raws.items()}
    if dirs:            # profiles checked on their own may extend shipped ones (e.g. a scan draft)
        for i, (r, _) in profiles._raw_profiles().items():
            plain.setdefault(i, r)
    for pid, (raw, p) in raws.items():
        try:
            resolved = profiles._resolve(pid, plain, [])
        except ObdMindError as exc:
            problems.setdefault(str(p), []).append(str(exc))
            continue
        sem = _semantic(pid, resolved)
        if sem:
            problems.setdefault(str(p), []).extend(sem)
    return problems
