#!/usr/bin/env python3
"""
Import module maps from comma.ai's opendbc (https://github.com/commaai/opendbc, MIT) into
generated OBDMind profiles.

For every car model opendbc knows, its fingerprint tables list each module (engine, ABS, power
steering, radar, ...) with its CAN address and the firmware versions comma.ai users' cars returned.
Each make's query settings say which identification requests the modules answer. We turn that into:

    profiles/<make>/opendbc/<model>.yaml   one profile per model (modules, addresses, firmware)
    profiles/<make>/opendbc/any-model.yaml every address seen on any model of the make
    profiles/THIRD_PARTY.md                the opendbc MIT notice and the commit used

The generated files are rewritten by every run: do not edit them. To add knowledge (verified
modules, code descriptions, service recipes), write a profile that `extends:` the generated one.

opendbc's files are Python. They are parsed with `ast` and only literal values, bytes([...]),
p16(), struct.pack and + are evaluated: their code is never imported or run.

Usage:
    python tools/import_opendbc.py                       # latest opendbc, every make
    python tools/import_opendbc.py --ref <commit> --makes toyota,honda,hyundai
    python tools/import_opendbc.py --source C:/src/opendbc  # a local checkout instead of a download
"""

from __future__ import annotations

import argparse
import ast
import json
import pathlib
import re
import shutil
import struct
import sys
import tarfile
import urllib.request
from typing import Any, Dict, List, Optional, Tuple

import yaml

ROOT = pathlib.Path(__file__).resolve().parent.parent
CACHE = ROOT / ".cache" / "opendbc"
REPO = "commaai/opendbc"
DEFAULT_MAKES = "all"
NOT_VEHICLES = {"body", "mock"}   # comma.ai's own robot and test fixtures
MAKE_NAMES = {
    "chrysler": "Chrysler / Jeep / Ram / Dodge", "ford": "Ford / Lincoln", "gm": "GM (Chevrolet, GMC, Buick, Cadillac)",
    "honda": "Honda / Acura", "hyundai": "Hyundai / Kia / Genesis", "mazda": "Mazda", "mg": "MG", "nissan": "Nissan / Infiniti",
    "psa": "Peugeot / Citroen / Opel (PSA)", "rivian": "Rivian", "subaru": "Subaru", "tesla": "Tesla",
    "toyota": "Toyota / Lexus", "volkswagen": "Volkswagen / Audi / Skoda / SEAT", "byd": "BYD",
}

# opendbc ECU names -> short descriptions for people
ECU_TEXT = {
    "engine": "engine control", "transmission": "transmission", "abs": "ABS / brakes", "eps": "power steering",
    "fwdRadar": "front radar (adaptive cruise)", "fwdCamera": "front camera (lane keeping)",
    "srs": "airbags (SRS)", "hvac": "climate control", "hybrid": "hybrid system", "dsu": "driving support unit",
    "vsa": "stability assist", "combinationMeter": "instrument cluster", "gateway": "gateway",
    "programmedFuelInjection": "fuel injection (PGM-FI)", "adas": "driver assistance", "parkingAdas": "parking assistance",
    "cornerRadar": "corner radar", "electricBrakeBooster": "electric brake booster", "shiftByWire": "shift by wire",
    "telematics": "telematics", "body": "body control", "debug": "debug", "unknown": "unknown",
}


class Unsupported(Exception):
    pass


class Ref(str):
    """A symbolic name such as Ecu.engine or CAR.TOYOTA_RAV4."""


# ---------------------------------------------------------------------------------------------
# A tiny, safe evaluator for the literal-ish expressions opendbc uses
# ---------------------------------------------------------------------------------------------
def dotted(node: ast.AST) -> str:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return dotted(node.value) + "." + node.attr
    raise Unsupported(ast.dump(node)[:80])


def ev(node: ast.AST, env: Dict[str, Any]) -> Any:
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, (ast.List, ast.Tuple)):
        out = []
        for e in node.elts:
            if isinstance(e, ast.Starred):
                out.extend(ev(e.value, env))
            else:
                out.append(ev(e, env))
        return out
    if isinstance(node, ast.ListComp):
        return list(_comprehension(node.elt, node.generators, env))
    if isinstance(node, ast.Subscript):
        base = ev(node.value, env)
        sl = node.slice
        if isinstance(sl, ast.Slice):
            parts = [ev(x, env) if x is not None else None for x in (sl.lower, sl.upper, sl.step)]
            return base[slice(*parts)]
        return base[ev(sl, env)]
    if isinstance(node, ast.UnaryOp):
        v = ev(node.operand, env)
        if isinstance(node.op, ast.USub):
            return -v
        if isinstance(node.op, ast.UAdd):
            return v
        raise Unsupported(type(node.op).__name__)
    if isinstance(node, ast.Dict):
        return {(tuple(k) if isinstance(k, list) else k): v
                for k, v in ((ev(k, env), ev(v, env)) for k, v in zip(node.keys, node.values))}
    if isinstance(node, (ast.Name, ast.Attribute)):
        name = dotted(node)
        if name in env:
            return env[name]
        if name.startswith(("Ecu.", "CAR.")):
            return Ref(name)
        raise Unsupported(name)
    if isinstance(node, ast.BinOp):
        a, b = ev(node.left, env), ev(node.right, env)
        ops = {ast.Add: lambda: a + b, ast.Sub: lambda: a - b, ast.BitOr: lambda: a | b,
               ast.BitAnd: lambda: a & b, ast.LShift: lambda: a << b, ast.RShift: lambda: a >> b,
               ast.Mult: lambda: a * b}
        if type(node.op) not in ops:
            raise Unsupported(type(node.op).__name__)
        return ops[type(node.op)]()
    if isinstance(node, ast.Call):
        fn = dotted(node.func)
        args = [ev(a, env) for a in node.args]
        if fn == "Request":
            kws = {k.arg: ev(k.value, env) for k in node.keywords}
            return {
                "request": args[0], "response": args[1],
                "ecus": [str(e).split(".", 1)[1] for e in kws.get("whitelist_ecus", [])],
                "rx_offset": kws.get("rx_offset", 8), "bus": kws.get("bus", 1),
                "logging": kws.get("logging", False), "obd_multiplexing": kws.get("obd_multiplexing", True),
            }
        if fn == "bytes" and len(args) == 1:
            return bytes(args[0])
        if fn == "p16" and len(args) == 1:
            return struct.pack("!H", args[0])
        if fn == "struct.pack" and args and args[0] in ("!H", ">H", "!I", ">I", "!B", "B"):
            return struct.pack(*args)
        raise Unsupported(f"call {fn}")
    raise Unsupported(type(node).__name__)


def _bind(target: ast.AST, value: Any, env: Dict[str, Any]) -> None:
    if isinstance(target, ast.Name):
        env[target.id] = value
    elif isinstance(target, (ast.Tuple, ast.List)) and len(target.elts) == len(value):
        for t, v in zip(target.elts, value):
            _bind(t, v, env)
    else:
        raise Unsupported("comprehension target")


def _comprehension(elt: ast.AST, gens: List[ast.comprehension], env: Dict[str, Any]):
    """[elt for a in X for b in Y if cond] over literal iterables, without running code."""
    if not gens:
        yield ev(elt, env)
        return
    g = gens[0]
    if g.is_async:
        raise Unsupported("async comprehension")
    for item in ev(g.iter, env):
        local = dict(env)
        _bind(g.target, item, local)
        if all(ev(c, local) for c in g.ifs):
            yield from _comprehension(elt, gens[1:], local)


def _assigned(st: ast.stmt) -> Optional[Tuple[str, ast.AST]]:
    """(name, value) of 'NAME = value' or 'NAME: type = value'."""
    if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
        return st.targets[0].id, st.value
    if isinstance(st, ast.AnnAssign) and isinstance(st.target, ast.Name) and st.value is not None:
        return st.target.id, st.value
    return None


def parse(path: pathlib.Path) -> ast.Module:
    return ast.parse(path.read_text(encoding="utf-8"), filename=str(path))


def class_constants(tree: ast.Module, env: Dict[str, Any], prefix: str = "") -> None:
    """Evaluate simple NAME = value assignments of every class into env as 'Class.NAME'."""
    for cls in (n for n in tree.body if isinstance(n, ast.ClassDef)):
        for st in cls.body:
            if isinstance(st, ast.Assign) and len(st.targets) == 1 and isinstance(st.targets[0], ast.Name):
                try:
                    env[f"{prefix}{cls.name}.{st.targets[0].id}"] = ev(st.value, env)
                except Unsupported:
                    pass


def module_constants(tree: ast.Module, env: Dict[str, Any]) -> None:
    for st in tree.body:
        a = _assigned(st)
        if a and a[0] not in ("FW_QUERY_CONFIG", "FW_VERSIONS"):
            try:
                env[a[0]] = ev(a[1], env)
            except (Unsupported, TypeError, ValueError, IndexError, KeyError):
                pass


def base_env(src: pathlib.Path) -> Dict[str, Any]:
    env: Dict[str, Any] = {}
    car = src / "opendbc" / "car"
    class_constants(parse(car / "uds.py"), env, prefix="uds.")
    class_constants(parse(car / "fw_query_definitions.py"), env)
    return env


# ---------------------------------------------------------------------------------------------
# One make
# ---------------------------------------------------------------------------------------------
def model_names(values: ast.Module) -> Dict[str, List[str]]:
    """CAR.<NAME> -> marketing names from its *CarDocs("...") entries."""
    out: Dict[str, List[str]] = {}
    for cls in (n for n in values.body if isinstance(n, ast.ClassDef) and n.name == "CAR"):
        for st in cls.body:
            if isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name):
                names = []
                for n in ast.walk(st.value):
                    if (isinstance(n, ast.Call) and isinstance(n.func, (ast.Name, ast.Attribute))
                            and dotted(n.func).endswith("CarDocs") and n.args
                            and isinstance(n.args[0], ast.Constant) and isinstance(n.args[0].value, str)):
                        names.append(n.args[0].value)
                out[st.targets[0].id] = names
    return out


def fw_query_config(values: ast.Module, env: Dict[str, Any]) -> Tuple[List[Dict[str, Any]], list, List[str]]:
    requests: List[Dict[str, Any]] = []
    extra: list = []
    skipped: List[str] = []
    for st in values.body:
        if not (isinstance(st, ast.Assign) and isinstance(st.targets[0], ast.Name)
                and st.targets[0].id == "FW_QUERY_CONFIG" and isinstance(st.value, ast.Call)):
            continue
        for kw in st.value.keywords:
            if kw.arg == "requests":
                elts = kw.value.elts if isinstance(kw.value, ast.List) else [kw.value]
                for r in elts:
                    try:
                        got = ev(r.value if isinstance(r, ast.Starred) else r, env)
                        got = got if isinstance(got, list) else [got]
                        if not all(isinstance(g, dict) for g in got):
                            raise Unsupported("not a Request(...)")
                        requests.extend(got)
                    except (Unsupported, IndexError, TypeError) as exc:
                        skipped.append(f"request at line {getattr(r, 'lineno', '?')}: {exc}")
            elif kw.arg == "extra_ecus" and isinstance(kw.value, ast.List):
                for e in kw.value.elts:
                    try:
                        ecu, addr, sub = ev(e, env)
                        extra.append((str(ecu).split(".", 1)[1], addr, sub))
                    except (Unsupported, ValueError) as exc:
                        skipped.append(f"extra ecu at line {getattr(e, 'lineno', '?')}: {exc}")
    return requests, extra, skipped


def fw_versions(fp: ast.Module, env: Dict[str, Any]) -> Dict[str, Dict[Tuple[str, int, Optional[int]], List[bytes]]]:
    for st in fp.body:
        a = _assigned(st)
        if a and a[0] == "FW_VERSIONS":
            raw = ev(a[1], env)
            out: Dict[str, Dict[Tuple[str, int, Optional[int]], List[bytes]]] = {}
            for car, ecus in raw.items():
                out[str(car).split(".", 1)[1]] = {(str(k[0]).split(".", 1)[1], k[1], k[2]): v for k, v in ecus.items()}
            return out
    return {}


def kebab(s: str) -> str:
    """camelCase module names: fwdRadar -> fwd-radar."""
    return re.sub(r"(?<!^)(?=[A-Z])", "-", s).lower()


def mod_name(ecu: str, addr: int, sub: Optional[int]) -> str:
    """Module name made unique by its address: hvac-7c4, fwd-radar-750-0f."""
    return f"{kebab(ecu)}-{addr:x}" + (f"-{sub:02x}" if sub is not None else "")


def slug(car: str) -> str:
    """Model constants: TOYOTA_RAV4_TSS2 -> toyota-rav4-tss2."""
    return car.lower().replace("_", "-")


def addr_key(addr: int, sub: Optional[int], rx_offset: int) -> str:
    key = f"can:{addr:03X}"
    if addr <= 0x7FF and rx_offset != 8:
        key += f"/{addr + rx_offset:03X}"
    if sub is not None:
        key += f".{sub:02X}"
    return key


def service_kind(req: List[bytes]) -> str:
    main = req[-1][:1] if req else b""
    if main in (b"\x22",):
        return "uds"
    if main in (b"\x1a", b"\x21"):
        return "kwp"
    return "obd"


def ecu_protocol(ecu: str, requests: List[Dict[str, Any]]) -> str:
    kinds = {service_kind(r["request"]) for r in requests
             if not r["logging"] and (not r["ecus"] or ecu in r["ecus"])} - {"obd"}
    return kinds.pop() if len(kinds) == 1 else "auto"


def ecu_reach(ecu: str, requests: List[Dict[str, Any]]) -> List[str]:
    reach = set()
    for r in requests:
        if r["logging"] or (r["ecus"] and ecu not in r["ecus"]):
            continue
        reach.add("obd-port" if r["bus"] == 1 and r["obd_multiplexing"] else f"harness-bus-{r['bus']}")
    return sorted(reach)


def rx_offset_for(ecu: str, requests: List[Dict[str, Any]]) -> int:
    offs = {r["rx_offset"] for r in requests if not r["ecus"] or ecu in r["ecus"]}
    return offs.pop() if len(offs) == 1 else 8


def fw_text(b: bytes) -> str:
    return b.rstrip(b"\x00").decode("latin-1")


def identify_section(requests: List[Dict[str, Any]]) -> List[Dict[str, Any]]:
    out = []
    for r in requests:
        out.append({
            "requests": [x.hex(" ").upper() for x in r["request"]],
            "responses": [x.hex(" ").upper() for x in r["response"]],
            "ecus": r["ecus"] or "all",
            "reach": "obd-port" if r["bus"] == 1 and r["obd_multiplexing"] else f"harness-bus-{r['bus']}",
            "logging_only": r["logging"],
        })
    return out


class Dumper(yaml.SafeDumper):
    pass


def _str(d: yaml.SafeDumper, s: str) -> yaml.Node:
    if any(ord(c) < 0x20 or ord(c) > 0x7E for c in s):
        return d.represent_scalar("tag:yaml.org,2002:str", s, style='"')
    return d.represent_scalar("tag:yaml.org,2002:str", s)


Dumper.add_representer(str, _str)


def write_profile(path: pathlib.Path, header: str, doc: Dict[str, Any]) -> None:
    body = yaml.dump(doc, Dumper=Dumper, sort_keys=False, width=200, allow_unicode=False)
    path.write_bytes((header + body).encode("utf-8"))


def import_make(src: pathlib.Path, make: str, commit: str, out_root: pathlib.Path,
                env0: Dict[str, Any]) -> Dict[str, Any]:
    car_dir = src / "opendbc" / "car" / make
    values = parse(car_dir / "values.py")
    env = dict(env0)
    module_constants(values, env)
    requests, extra, skipped = fw_query_config(values, env)
    names = model_names(values)
    fps = fw_versions(parse(car_dir / "fingerprints.py"), env)

    out_dir = out_root / make / "opendbc"
    if out_dir.exists():
        shutil.rmtree(out_dir)
    out_dir.mkdir(parents=True)
    source = {"name": "opendbc", "repo": f"https://github.com/{REPO}", "commit": commit, "license": "MIT",
              "files": [f"opendbc/car/{make}/fingerprints.py", f"opendbc/car/{make}/values.py"]}
    header = ("# yaml-language-server: $schema=../../schema.json\n"
              f"# GENERATED by tools/import_opendbc.py from {REPO} @ {commit[:12]} (MIT, see profiles/THIRD_PARTY.md).\n"
              "# Do not edit: re-running the importer rewrites this file. To add knowledge, write a profile\n"
              "# that extends this one (extends: <id>).\n")
    ident = identify_section(requests)
    notes = ("Modules and firmware versions as seen by comma.ai openpilot users. 'reach' says how comma.ai "
             "queried the module: obd-port (the OBD socket) or harness-bus-N (their camera harness, which may "
             "not be reachable from the OBD socket). Not yet confirmed by OBDMind.")

    def module(ecu: str, addr: int, sub: Optional[int], name: str, fws: Optional[List[bytes]]) -> Dict[str, Any]:
        m: Dict[str, Any] = {"name": name, "address": addr_key(addr, sub, rx_offset_for(ecu, requests)),
                             "protocol": ecu_protocol(ecu, requests), "description": ECU_TEXT.get(ecu, kebab(ecu)),
                             "verified": False, "seen_by": "opendbc", "reach": ecu_reach(ecu, requests)}
        if fws is not None:
            m["fw_versions"] = sorted({fw_text(b) for b in fws})
        return m

    union: Dict[Tuple[int, Optional[int]], Dict[str, Any]] = {}
    count = 0
    for car, ecus in sorted(fps.items()):
        mods: List[Dict[str, Any]] = []
        used_names: Dict[str, int] = {}
        for (ecu, addr, sub), fws in sorted(ecus.items(), key=lambda x: (x[0][1], x[0][2] or -1)):
            name = kebab(ecu)
            used_names[name] = used_names.get(name, 0) + 1
            if used_names[name] > 1:
                name = mod_name(ecu, addr, sub)
            mods.append(module(ecu, addr, sub, name, fws))
            union.setdefault((addr, sub), module(ecu, addr, sub, mod_name(ecu, addr, sub), None))
        have = {(addr, sub) for (_, addr, sub) in ecus}
        for ecu, addr, sub in extra:
            if (addr, sub) not in have:
                m = module(ecu, addr, sub, mod_name(ecu, addr, sub), None)
                m["description"] += " (present on some models of this make)"
                mods.append(m)
        model_list = names.get(car) or [car.replace("_", " ").title()]
        doc = {"id": f"{slug(car)}-opendbc", "name": model_list[0] + (" (+ variants)" if len(model_list) > 1 else ""),
               "make": make, "models": model_list, "verified": False, "links": ["mx", "sim"],
               "source": source, "notes": notes, "modules": mods, "identify": ident}
        write_profile(out_dir / f"{slug(car)}.yaml", header, doc)
        count += 1

    for ecu, addr, sub in extra:
        union.setdefault((addr, sub), module(ecu, addr, sub, mod_name(ecu, addr, sub), None))
    if not count and not union:  # nothing known for this make (e.g. an empty table upstream)
        shutil.rmtree(out_dir)
        if out_dir.parent.exists() and not any(out_dir.parent.iterdir()):
            out_dir.parent.rmdir()
        return {"make": make, "models": 0, "addresses": 0, "requests": len(requests), "skipped": skipped}
    any_doc = {"id": f"{make}-any-model-opendbc", "name": f"{MAKE_NAMES.get(make, make.title())}: any model (every address opendbc knows)",
               "make": make, "models": sorted({n for v in names.values() for n in v}), "verified": False,
               "links": ["mx", "sim"], "source": source, "notes": notes,
               "modules": [union[k] for k in sorted(union, key=lambda x: (x[0], x[1] or -1))], "identify": ident}
    write_profile(out_dir / "any-model.yaml", header, any_doc)
    return {"make": make, "models": count, "addresses": len(union), "requests": len(requests), "skipped": skipped}


# ---------------------------------------------------------------------------------------------
# Source download and notice
# ---------------------------------------------------------------------------------------------
def latest_commit() -> str:
    with urllib.request.urlopen(f"https://api.github.com/repos/{REPO}/commits/master", timeout=30) as r:
        return json.load(r)["sha"]


def fetch(commit: str) -> pathlib.Path:
    dest = CACHE / commit
    if (dest / "opendbc" / "car").is_dir():
        return dest
    CACHE.mkdir(parents=True, exist_ok=True)
    tgz = CACHE / f"{commit}.tar.gz"
    print(f"Downloading {REPO} @ {commit[:12]} ...")
    urllib.request.urlretrieve(f"https://codeload.github.com/{REPO}/tar.gz/{commit}", tgz)
    dest.mkdir(parents=True, exist_ok=True)
    with tarfile.open(tgz) as tf:
        for m in tf.getmembers():
            parts = pathlib.PurePosixPath(m.name).parts[1:]  # strip the top folder
            if not parts or m.issym() or m.islnk() or ".." in parts or not (m.isfile() or m.isdir()):
                continue
            target = dest.joinpath(*parts)
            if m.isdir():
                target.mkdir(parents=True, exist_ok=True)
            else:
                target.parent.mkdir(parents=True, exist_ok=True)
                f = tf.extractfile(m)
                if f:
                    target.write_bytes(f.read())
    tgz.unlink()
    return dest


def write_notice(src: pathlib.Path, commit: str, out_root: pathlib.Path, makes: List[str]) -> None:
    lic = (src / "LICENSE").read_text(encoding="utf-8").strip()
    text = (
        "# Third-party data in profiles/\n\n"
        "Profiles are CC0 (see LICENSE in this folder), except the generated files listed here, which\n"
        "are derived from third-party data and keep that data's license.\n\n"
        "## opendbc (comma.ai)\n\n"
        f"- Source: https://github.com/{REPO} at commit `{commit}`\n"
        f"- Files generated: `profiles/<make>/opendbc/*.yaml` for: {', '.join(sorted(makes))}\n"
        "- Generated by `tools/import_opendbc.py`: module addresses, identification requests and firmware\n"
        "  versions from each make's `fingerprints.py` and `values.py`.\n\n"
        "```\n" + lic + "\n```\n")
    (out_root / "THIRD_PARTY.md").write_bytes(text.encode("utf-8"))


def main(argv: Optional[List[str]] = None) -> int:
    p = argparse.ArgumentParser(description="Generate OBDMind profiles from comma.ai opendbc.")
    p.add_argument("--ref", help="opendbc commit (default: latest master)")
    p.add_argument("--source", help="local opendbc checkout instead of a download")
    p.add_argument("--makes", default=DEFAULT_MAKES, help=f"comma list or 'all' (default {DEFAULT_MAKES})")
    p.add_argument("--out", default=str(ROOT / "profiles"))
    a = p.parse_args(argv)

    if a.source:
        src, commit = pathlib.Path(a.source), a.ref or "local"
    else:
        commit = a.ref or latest_commit()
        src = fetch(commit)
    car = src / "opendbc" / "car"
    available = sorted(d.name for d in car.iterdir()
                       if (d / "fingerprints.py").is_file() and d.name not in NOT_VEHICLES)
    makes = available if a.makes == "all" else [m.strip() for m in a.makes.split(",") if m.strip()]
    unknown = set(makes) - set(available)
    if unknown:
        print(f"unknown makes: {', '.join(sorted(unknown))} (available: {', '.join(available)})", file=sys.stderr)
        return 2

    out_root = pathlib.Path(a.out)
    env0 = base_env(src)
    done = []
    for make in makes:
        r = import_make(src, make, commit, out_root, env0)
        done.append(make)
        print(f"{make:12s} {r['models']:3d} models, {r['addresses']:3d} module addresses, {r['requests']} id requests")
        for s in r["skipped"]:
            print(f"             skipped {s}")
    # keep makes imported earlier in the notice
    prev = sorted({d.parent.name for d in out_root.glob("*/opendbc") if d.is_dir()})
    write_notice(src, commit, out_root, sorted(set(prev) | set(done)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
