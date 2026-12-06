"""Where OBDMind finds vehicle profiles (open, shipped) and manufacturer data (private, never shipped).

Profiles:  $OBDMIND_PROFILES, ~/.obdmind/profiles, <repo>/profiles, then the copy in the package.
Mfr data:  $OBDMIND_DATA, <repo>/private, ~/.obdmind/data. One folder per make:
           <data>/<make>/{sgbd,dtc,docs,captures,signalsets}/
My data:   what OBDMind writes for the person, in one folder: $OBDMIND_MY_DATA, else <repo>/my-data
           (gitignored) when running from a checkout, else ~/.obdmind/my-data. Subfolders:
           reports/, captures/, logs/ (sensor CSVs), recordings/ (private), to-send/ (ready to email: crash reports,
           vehicle contributions).
"""

from __future__ import annotations

import os
import pathlib
from typing import List

PKG = pathlib.Path(__file__).resolve().parent
REPO = PKG.parent.parent  # src/obdmind -> repo root when running from a checkout


def home() -> pathlib.Path:
    return pathlib.Path(os.environ.get("OBDMIND_HOME", pathlib.Path.home() / ".obdmind"))


def my_data() -> pathlib.Path:
    """In the OBDMind folder when running from it, so people find their files there."""
    if os.environ.get("OBDMIND_MY_DATA"):
        return pathlib.Path(os.environ["OBDMIND_MY_DATA"])
    if (REPO / "my-data" / "README.md").is_file():
        return REPO / "my-data"
    return home() / "my-data"


def reports_dir() -> pathlib.Path:
    return my_data() / "reports"


def captures_dir() -> pathlib.Path:
    return my_data() / "captures"


def logs_dir() -> pathlib.Path:
    """obdmind log: sensor recordings as CSV."""
    return my_data() / "logs"


def recordings_dir() -> pathlib.Path:
    """--record files: they keep the full VIN, so they are never sent."""
    return my_data() / "recordings"


def to_send_dir() -> pathlib.Path:
    """Only files made to be emailed to the developer, already cleaned (VIN serial hidden)."""
    return my_data() / "to-send"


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
