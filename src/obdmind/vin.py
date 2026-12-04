"""VIN decoding: offline (model year, check digit, make) and online through NHTSA vPIC.

vPIC (https://vpic.nhtsa.dot.gov/api/) is the US government's free VIN decoder. It knows vehicles
sold in the US best; others often decode to make and year only. Results are cached in
~/.obdmind/vin-cache.json. Only the VIN is sent. Set OBDMIND_OFFLINE=1 (or pass online=False) to
never contact it. A network failure is never an error: the offline result is returned.
"""

from __future__ import annotations

import datetime
import json
import os
import urllib.request
from typing import Any, Callable, Dict, List, Optional

from . import paths

VPIC_URL = "https://vpic.nhtsa.dot.gov/api/vehicles/DecodeVinValues/{vin}?format=json"
YEAR_CODES = "ABCDEFGHJKLMNPRSTVWXY123456789"          # 30-year cycle: A = 1980 or 2010
_WEIGHTS = (8, 7, 6, 5, 4, 3, 2, 10, 0, 9, 8, 7, 6, 5, 4, 3, 2)
_VALUES = {**{str(d): d for d in range(10)},
           **dict(zip("ABCDEFGH", range(1, 9))), **dict(zip("JKLMN", range(1, 6))), "P": 7, "R": 9,
           **dict(zip("STUVWXYZ", range(2, 10)))}
# vPIC field -> our key. Only these are kept.
VPIC_FIELDS = {
    "Make": "make_name", "Manufacturer": "manufacturer", "Model": "model", "ModelYear": "year",
    "Series": "series", "Trim": "trim", "BodyClass": "body", "VehicleType": "vehicle_type",
    "DisplacementL": "displacement_l", "EngineCylinders": "cylinders", "EngineModel": "engine",
    "FuelTypePrimary": "fuel", "DriveType": "drive", "TransmissionStyle": "transmission",
    "PlantCountry": "plant_country",
}

Fetch = Callable[[str], Dict[str, Any]]


def clean(vin: Optional[str]) -> str:
    return "".join(c for c in (vin or "").upper() if c.isalnum())


def valid(vin: str) -> bool:
    return len(vin) == 17 and all(c in _VALUES for c in vin)


def check_digit_ok(vin: str) -> Optional[bool]:
    """Position 9 check digit (required in North America; None if the VIN cannot be checked)."""
    if not valid(vin):
        return None
    total = sum(_VALUES[c] * w for c, w in zip(vin, _WEIGHTS))
    expected = "X" if total % 11 == 10 else str(total % 11)
    return vin[8] == expected


def model_years(vin: str) -> List[int]:
    """Candidate model years from position 10 (two, 30 years apart)."""
    if len(vin) != 17 or vin[9] not in YEAR_CODES:
        return []
    i = YEAR_CODES.index(vin[9])
    return [1980 + i, 2010 + i]


def model_year(vin: str, today: Optional[datetime.date] = None) -> Optional[int]:
    """Best guess. North American VINs (first character 1-5): position 7 is a letter for
    2010-2039 and a digit for 1980-2009. Others: the latest candidate not in the future."""
    years = model_years(vin)
    if not years:
        return None
    if vin[0] in "12345" and vin[6].isalnum():
        return years[1] if vin[6].isalpha() else years[0]
    limit = (today or datetime.date.today()).year + 1
    past = [y for y in years if y <= limit]
    return max(past) if past else min(years)


def decode_offline(vin: str) -> Dict[str, Any]:
    from .discovery import make_from_vin

    vin = clean(vin)
    out: Dict[str, Any] = {"vin": vin, "wmi": vin[:3] or None, "make": make_from_vin(vin) or None,
                           "year": model_year(vin), "check_digit_ok": check_digit_ok(vin),
                           "source": "offline"}
    if not valid(vin):
        out["warning"] = "not a valid 17-character VIN"
    return out


def _http_fetch(url: str) -> Dict[str, Any]:
    req = urllib.request.Request(url, headers={"User-Agent": "obdmind"})
    with urllib.request.urlopen(req, timeout=8) as r:   # noqa: S310 (fixed https URL)
        return json.loads(r.read().decode("utf-8"))


def parse_vpic(data: Dict[str, Any]) -> Dict[str, Any]:
    res = (data.get("Results") or [{}])[0]
    out: Dict[str, Any] = {}
    for src, key in VPIC_FIELDS.items():
        val = str(res.get(src) or "").strip()
        if val and val.lower() not in ("not applicable", "null"):
            out[key] = val
    if out.get("year", "").isdigit():
        out["year"] = int(out["year"])
    else:
        out.pop("year", None)
    codes = str(res.get("ErrorCode") or "0")
    if codes not in ("0", ""):
        out["vpic_note"] = str(res.get("ErrorText") or "").strip()
    return out


def _cache_path():
    return paths.home() / "vin-cache.json"


def _cache_load() -> Dict[str, Any]:
    try:
        return json.loads(_cache_path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def _cache_save(cache: Dict[str, Any]) -> None:
    p = _cache_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(cache, indent=1, sort_keys=True), encoding="utf-8")


def online_allowed() -> bool:
    return os.environ.get("OBDMIND_OFFLINE", "").strip().lower() not in ("1", "true", "yes")


def decode(vin: str, online: Optional[bool] = None, fetch: Optional[Fetch] = None,
           use_cache: bool = True) -> Dict[str, Any]:
    """Offline decode, completed by vPIC when online. Never raises for network problems."""
    out = decode_offline(vin)
    if online is None:
        online = online_allowed()
    if not online or not valid(out["vin"]):
        return out
    cache = _cache_load() if use_cache else {}
    hit = cache.get(out["vin"])
    if hit is None:
        try:
            hit = parse_vpic((fetch or _http_fetch)(VPIC_URL.format(vin=out["vin"])))
        except Exception as exc:   # offline, timeout, bad answer: keep the offline result
            out["vpic_error"] = f"{type(exc).__name__}: {exc}"[:200]
            return out
        if use_cache:
            cache[out["vin"]] = hit
            _cache_save(cache)
    out.update({k: v for k, v in hit.items() if v not in (None, "")})
    out["source"] = "vpic"
    return out


def describe(v: Dict[str, Any]) -> str:
    """'2018 Chevrolet Corvette Stingray (6.2 L, Coupe)' from a decode result."""
    name = " ".join(str(x) for x in (v.get("year"), make_title(v.get("make_name") or v.get("make") or ""),
                                     v.get("model"), v.get("trim") or v.get("series")) if x)
    extra = ", ".join(x for x in (f"{float(v['displacement_l']):.1f} L" if _num(v.get("displacement_l")) else "",
                                  v.get("body", "")) if x)
    return f"{name} ({extra})" if extra else name


def make_title(name: str) -> str:
    """CHEVROLET -> Chevrolet, BMW stays BMW (short names are acronyms: BMW, GMC, MG, KIA)."""
    return " ".join(w.upper() if len(w) <= 3 else w.title() for w in name.split())


def _num(x: Any) -> bool:
    try:
        float(x)
        return True
    except (TypeError, ValueError):
        return False
