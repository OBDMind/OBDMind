"""Where OBDMind finds vehicle profiles (open, shipped) and manufacturer data (private, never shipped).

Profiles:  $OBDMIND_PROFILES, ~/.obdmind/profiles, <repo>/profiles, then the copy in the package.
Mfr data:  $OBDMIND_DATA, <repo>/private, ~/.obdmind/data. One folder per make:
           <data>/<make>/{sgbd,dtc,docs,captures,signalsets}/
Reports:   $OBDMIND_REPORTS, <repo>/reports (gitignored) when running from a checkout, else
           ~/.obdmind/reports.
Captures:  $OBDMIND_CAPTURES, <repo>/captures (gitignored) when running from a checkout, else
           ~/.obdmind/captures. Next to the reports, so people find them in the OBDMind folder.
"""

from __future__ import annotations

import os
import pathlib
from typing import List

PKG = pathlib.Path(__file__).resolve().parent
REPO = PKG.parent.parent  # src/obdmind -> repo root when running from a checkout


def home() -> pathlib.Path:
    return pathlib.Path(os.environ.get("OBDMIND_HOME", pathlib.Path.home() / ".obdmind"))


def reports_dir() -> pathlib.Path:
    if os.environ.get("OBDMIND_REPORTS"):
        return pathlib.Path(os.environ["OBDMIND_REPORTS"])
    if (REPO / "reports" / "README.md").is_file():
        return REPO / "reports"
    return home() / "reports"


def captures_dir() -> pathlib.Path:
    if os.environ.get("OBDMIND_CAPTURES"):
        return pathlib.Path(os.environ["OBDMIND_CAPTURES"])
    if (REPO / "captures" / "README.md").is_file():
        return REPO / "captures"
    return home() / "captures"


def profile_dirs() -> List[pathlib.Path]:
    dirs = []
    if os.environ.get("OBDMIND_PROFILES"):
        dirs.append(pathlib.Path(os.environ["OBDMIND_PROFILES"]))
    dirs += [home() / "profiles", REPO / "profiles", PKG / "_profiles"]
    return [d for d in dirs if d.is_dir()]


def data_dirs() -> List[pathlib.Path]:
    dirs = []
    if os.environ.get("OBDMIND_DATA"):
        dirs.append(pathlib.Path(os.environ["OBDMIND_DATA"]))
    dirs += [REPO / "private", home() / "data"]
    return [d for d in dirs if d.is_dir()]


def find_data(make: str, sub: str, pattern: str) -> List[pathlib.Path]:
    """All files matching pattern under <data>/<make>/<sub>/ (recursive)."""
    out: List[pathlib.Path] = []
    for d in data_dirs():
        base = d / make / sub
        if base.is_dir():
            out += sorted(base.rglob(pattern))
    return out
