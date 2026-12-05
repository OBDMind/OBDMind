"""Vehicle profiles: what OBDMind knows about a make / model, as data (YAML), not code.

A profile lists the modules and how to reach them, which identifiers hold service data, and the
service-reset recipe. Adding a vehicle means adding a file under profiles/<make>/. See
profiles/README.md and profiles/_template/vehicle.yaml for the format.

Layers: a profile can say `extends: <other id>`. It inherits everything from that profile and
overrides what it states itself (modules are merged by name). Generated profiles (imported from
outside sources, e.g. profiles/toyota/opendbc/) are the base; hand-made or capture-made profiles
extend them, so re-running an importer never overwrites human work.
"""

from __future__ import annotations

import copy
import dataclasses
import json
import pathlib
import re
from typing import Any, Dict, List, Optional, Tuple

from . import paths
from .errors import ProfileError
from .links.base import Address


@dataclasses.dataclass
class Module:
    name: str
    address: Address
    protocol: str = "uds"          # uds | kwp | gmlan | auto
    description: str = ""
    verified: bool = False
    dtc_request: str = ""          # hex override, e.g. "18 02 FF FF" (default: 19 02 2D / 18 02 FF 00)
    raw: Dict[str, Any] = dataclasses.field(default_factory=dict, repr=False)


@dataclasses.dataclass
class Profile:
    id: str
    name: str
    make: str
    path: pathlib.Path
    raw: Dict[str, Any]
    modules: List[Module]

    @property
    def links(self) -> List[str]:
        return list(self.raw.get("links") or [])

    @property
    def verified(self) -> bool:
        return bool(self.raw.get("verified", False))

    @property
    def scan(self) -> Dict[str, Any]:
        """How to find modules not listed: {'scheme': 'bmw', 'from': 0, 'to': 0xFF, 'skip': [...]}."""
        return dict(self.raw.get("scan") or {})

    @property
    def service(self) -> Dict[str, Any]:
        return dict(self.raw.get("service") or {})

    @property
    def lineage(self) -> List[str]:
        """This profile's id, then the ids it extends, nearest first (model -> shared -> ...)."""
        out = [self.id]
        raws = _raw_profiles()
        parent = self.raw.get("extends")
        while parent and parent not in out:
            out.append(parent)
            parent = (raws.get(parent) or ({}, None))[0].get("extends")
        return out

    def module(self, name: str) -> Module:
        for m in self.modules:
            if m.name == name:
                return m
        raise ProfileError(f"profile {self.id} has no module '{name}'")

    def matches_vin(self, vin: str, vehicle: Optional[Dict[str, Any]] = None) -> bool:
        """vehicle: a decode from obdmind.vin (year, model). Unknown year or model never excludes."""
        from .vin import model_year

        match = self.raw.get("match") or {}
        wmis = match.get("wmi") or []
        if not any(vin.upper().startswith(w.upper()) for w in wmis):
            return False
        if match.get("vin") and re.match(match["vin"], vin.upper()) is None:
            return False
        year = (vehicle or {}).get("year") or model_year(vin.upper())
        years = match.get("years")
        if years and year and not years[0] <= int(year) <= years[1]:
            return False
        model = (vehicle or {}).get("model")
        if match.get("model") and model and re.search(match["model"], str(model), re.I) is None:
            return False
        return True

    def summary(self) -> Dict[str, Any]:
        return {"id": self.id, "name": self.name, "make": self.make, "links": self.links,
                "verified": self.verified, "extends": self.raw.get("extends"),
                "source": (self.raw.get("source") or {}).get("name", "obdmind"),
                "modules": [m.name for m in self.modules],
                "service_status": [s.get("name") for s in self.service.get("status", [])],
                "service_reset": bool(self.service.get("reset"))}


def _parse_int(v: Any) -> int:
    return v if isinstance(v, int) else int(str(v), 16)


def _read(path: pathlib.Path) -> Dict[str, Any]:
    text = path.read_text(encoding="utf-8")
    if path.suffix in (".yaml", ".yml"):
        import yaml

        loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
        raw = yaml.load(text, Loader=loader) or {}
    else:
        raw = json.loads(text)
    if not isinstance(raw, dict) or "id" not in raw:
        raise ProfileError(f"{path}: not a profile (no 'id')")
    return raw


def merge(base: Dict[str, Any], over: Dict[str, Any]) -> Dict[str, Any]:
    """Overlay `over` on `base`: dicts merge recursively, modules merge by name, other values
    (and other lists) are replaced."""
    out = copy.deepcopy(base)
    for k, v in over.items():
        if k == "modules" and isinstance(v, list):
            mods = {m["name"]: m for m in out.get("modules") or []}
            for m in v:
                mods[m["name"]] = merge(mods.get(m["name"], {}), m)
            out["modules"] = list(mods.values())
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge(out[k], v)
        else:
            out[k] = copy.deepcopy(v)
    return out


def _build(raw: Dict[str, Any], path: pathlib.Path) -> Profile:
    raw = copy.deepcopy(raw)
    try:
        mods = [Module(m["name"], Address.parse(str(m["address"])), m.get("protocol", "uds"),
                       m.get("description", ""), bool(m.get("verified", False)),
                       str(m.get("dtc_request", "")), m)
                for m in raw.get("modules") or []]
        for s in (raw.get("service") or {}).get("status", []):
            s["did"] = _parse_int(s["did"])
        return Profile(raw["id"], raw.get("name", raw["id"]), raw.get("make", path.parent.name),
                       path, raw, mods)
    except (KeyError, ValueError, TypeError) as exc:
        raise ProfileError(f"{path}: {exc}") from exc


def load(path: pathlib.Path) -> Profile:
    """One profile file on its own (an `extends` is resolved against the known profiles)."""
    raw = _read(path)
    if raw.get("extends"):
        raws = {i: r for i, (r, _) in _raw_profiles().items()}
        raws[raw["id"]] = raw
        raw = _resolve(raw["id"], raws, [])
    return _build(raw, path)


def _resolve(pid: str, raws: Dict[str, Dict[str, Any]], chain: List[str]) -> Dict[str, Any]:
    if pid in chain:
        raise ProfileError(f"profile 'extends' loop: {' -> '.join(chain + [pid])}")
    if pid not in raws:
        raise ProfileError(f"profile '{chain[-1] if chain else pid}' extends unknown profile '{pid}'")
    raw = raws[pid]
    parent = raw.get("extends")
    if not parent:
        return raw
    resolved = merge(_resolve(parent, raws, chain + [pid]), raw)
    resolved["family"] = bool(raw.get("family", False))   # a model profile is not a family
    resolved.pop("extends", None)
    resolved["extends"] = parent
    return resolved


def _files() -> List[pathlib.Path]:
    out = []
    for d in paths.profile_dirs():
        out += [p for p in sorted(d.rglob("*.y*ml"))
                if not any(part.startswith("_") for part in p.relative_to(d).parts[:-1])
                and p.name != "codes.yaml"]                      # code tables, not profiles
    return out


_CACHE: Dict[str, Any] = {}


def _raw_profiles() -> Dict[str, Tuple[Dict[str, Any], pathlib.Path]]:
    """id -> (raw, path) for every profile file; the first directory wins (user copies override)."""
    files = _files()
    key = tuple((str(p), p.stat().st_mtime_ns) for p in files)
    if _CACHE.get("key") != key:
        found: Dict[str, Tuple[Dict[str, Any], pathlib.Path]] = {}
        for p in files:
            raw = _read(p)
            found.setdefault(raw["id"], (raw, p))
        _CACHE.update(key=key, raws=found, built=None)
    return _CACHE["raws"]


def all_profiles() -> Dict[str, Profile]:
    raws = _raw_profiles()
    if _CACHE.get("built") is None:
        plain = {i: r for i, (r, _) in raws.items()}
        _CACHE["built"] = {i: _build(_resolve(i, plain, []), p) for i, (_, p) in raws.items()}
    return _CACHE["built"]


def get(profile_id: str) -> Profile:
    profs = all_profiles()
    if profile_id not in profs:
        raise ProfileError(f"no profile '{profile_id}' (have: {', '.join(sorted(profs))})")
    return profs[profile_id]


def for_vin(vin: str, vehicle: Optional[Dict[str, Any]] = None) -> List[Profile]:
    return [p for p in all_profiles().values() if p.matches_vin(vin, vehicle)]


def most_specific(profs: List[Profile]) -> List[Profile]:
    """Drop every profile that another one in the list extends: a model profile wins over the
    shared profile it builds on (R 1250 GS over BMW Motorrad), which still serves models that have
    no profile of their own."""
    ancestors = {a for p in profs for a in p.lineage[1:]}
    return [p for p in profs if p.id not in ancestors]


def recipe_tested(profile: Profile, recipe: Dict[str, Any]) -> Tuple[bool, str]:
    """Whether a recipe counts as tested for this profile, and a sentence saying why.

    With `tested_on`, only the listed profiles (and profiles extending them) count as tested; a
    vehicle that only matches the shared profile is told where it was tested instead. Without it,
    the recipe's own `verified` flag decides (older profiles)."""
    tested = recipe.get("tested_on") or []
    if not tested:
        return bool(recipe.get("verified", False)), ""
    where = "; ".join(f"{t['vehicle']}" + (f" ({t['date']})" if t.get("date") else "") for t in tested)
    if any(t["profile"] in profile.lineage for t in tested):
        return True, f"Tested on {where}."
    return False, (f"Tested on {where}, not yet on this model (profile {profile.id}): expected to "
                   "work on the same family, not confirmed. If it works, add the model to tested_on.")


def generic() -> Optional[Profile]:
    return all_profiles().get("generic-obd2")
