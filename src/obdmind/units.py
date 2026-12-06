"""Units shown to people: US customary by default (miles, mph, deg F, psi), metric on request.
Chosen by, first to last: `--units metric`, OBDMIND_UNITS=metric, the saved setting (the window's
Settings page: `~/.obdmind/settings.json`), else US.

Vehicles store metric values (a US-market BMW keeps its odometer in km and converts for the
dashboard), so profiles, plans and the bytes sent stay metric: conversion happens only for what is
displayed and for distances people type in (`mi=6000` becomes 10,000 km for the vehicle).
"""

from __future__ import annotations

import os
from typing import Any, Dict, Tuple

KM_PER_MI = 1.609344


def system() -> str:
    """'us' (default) or 'metric'."""
    v = os.environ.get("OBDMIND_UNITS") or saved()
    return "metric" if v.strip().lower() in ("metric", "si", "km") else "us"


def _settings_path() -> Any:
    from . import paths

    return paths.home() / "settings.json"


def saved() -> str:
    """The units saved in the settings file ('' when none)."""
    import json

    try:
        return str(json.loads(_settings_path().read_text(encoding="utf-8")).get("units") or "")
    except (OSError, ValueError, AttributeError):
        return ""


def save(choice: str) -> str:
    """Save 'us' or 'metric' as the default for every OBDMind command and the window."""
    import json

    choice = "metric" if choice.strip().lower() in ("metric", "si", "km") else "us"
    path = _settings_path()
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        data = data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        data = {}
    data["units"] = choice
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")
    return choice


def show(value: Any, unit: str) -> Tuple[Any, str]:
    """A value in the vehicle's metric unit, as shown to people."""
    if system() == "metric" or isinstance(value, bool) or not isinstance(value, (int, float)):
        return value, unit
    if unit == "km":
        return round(value / KM_PER_MI), "mi"
    if unit == "km/h":
        return round(value / KM_PER_MI), "mph"
    if unit in ("°C", "degC", "C"):
        return round(value * 9 / 5 + 32, 1), "°F"
    if unit == "kPa":
        return round(value * 0.145038, 1), "psi"
    return value, unit


def text(value: Any, unit: str) -> str:
    """A value with its unit as people read it, in the chosen units: '181.4°F', '1700 rpm', '3.1%'."""
    value, unit = show(value, unit)
    if isinstance(value, float):
        value = round(value, 4)
        value = f"{value:.0f}" if value.is_integer() else f"{value:g}"
    if not unit:
        return str(value)
    return f"{value}{'' if unit[:1] in ('%', '°') else ' '}{unit}"


def distance_params(params: Dict[str, Any]) -> Dict[str, Any]:
    """Recipe parameters with a distance given in miles turned into km, rounded to a whole 1,000 km:
    service intervals are round metric values (BMW's 6,000 mi US interval is its 10,000 km one), and
    a BMW Motorrad dashboard refused the exact 9,656 km but took 10,000."""
    out = dict(params)
    if "mi" in out and "km" not in out:
        out["km"] = int(round(float(out.pop("mi")) * KM_PER_MI / 1000.0)) * 1000
    return out


def param_help(params: Dict[str, str]) -> Dict[str, str]:
    """Recipe parameter descriptions as shown to people: in US units, ask for miles."""
    if system() == "metric" or "km" not in params:
        return dict(params)
    out = {k: v for k, v in params.items() if k != "km"}
    out["mi"] = "distance to the next service in miles (e.g. 6000); sent to the vehicle in km, rounded to a whole 1,000 km"
    return out
