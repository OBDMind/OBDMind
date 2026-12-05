"""Crash reports: when OBDMind itself fails (a bug, not an answer from the vehicle or adapter),
save one zip that the person can email to the developer. Nothing is ever sent automatically.

The zip holds the error, versions, the command, the adapter's identity and the last adapter
traffic, so a bug tied to one adapter maker or firmware can be reproduced. Before writing,
VINs are cut to their first 11 characters, answers to VIN reads are blanked, and the home
folder path (which holds the user name) is replaced by "~".
"""

from __future__ import annotations

import collections
import datetime
import os
import pathlib
import platform
import re
import sys
import traceback
import zipfile
from typing import Any, Deque, Optional, Sequence

DEV_EMAIL = "endurodave.dev@gmail.com"

TRAFFIC: Deque[str] = collections.deque(maxlen=400)
_LINK: Any = None

# Requests whose answer is the VIN: OBD-II 09 02, UDS 22 F1 90, KWP / GMLAN 1A 90.
_VIN_READS = ("0902", "22F190", "1A90")
_VIN = re.compile(r"\b([A-HJ-NPR-Z0-9]{11})[A-HJ-NPR-Z0-9]{6}\b")

WHAT_IS_IN_IT = """\
The file is a zip holding:
  - the error, and where in OBDMind it happened
  - the OBDMind, Python and operating system versions, and the command you ran
  - your adapter's name and versions, and how it is connected (Bluetooth, USB, network; port)
  - the last messages between OBDMind and the adapter: the vehicle's answers, such as module
    part numbers, trouble codes and readings
It does not hold your full VIN (the last 6 characters are hidden and answers to VIN reads are
removed), your name, or any other file from your computer. Open the zip to see for yourself."""


def hides_vin(request: str) -> bool:
    return request.replace(" ", "").upper().startswith(_VIN_READS)


def note(source: str, request: str, answer: str) -> None:
    """Remember one exchange with the adapter (the last few hundred are kept, in memory only)."""
    if hides_vin(request):
        answer = "(answer hidden: it holds the VIN)"
    t = datetime.datetime.now().strftime("%H:%M:%S.%f")[:-3]
    TRAFFIC.append(f"{t} [{source}] {request} -> {answer}")


def set_link(link: Any) -> None:
    global _LINK
    _LINK = link


def crash_dir() -> pathlib.Path:
    from . import paths

    if os.environ.get("OBDMIND_CRASH"):
        return pathlib.Path(os.environ["OBDMIND_CRASH"])
    return paths.reports_dir().parent / "crash-reports"


def scrub(text: str) -> str:
    """Hide VIN serials and the home folder (it holds the user name)."""
    text = _VIN.sub(lambda m: m.group(1) + "******", text)
    home = str(pathlib.Path.home())
    for form in {home, home.replace("\\", "/"), home.replace("\\", "\\\\")}:
        text = text.replace(form, "~")
    return text


def _adapter_text() -> str:
    link = _LINK
    if link is None:
        return "No adapter was open."
    inner = getattr(link, "inner", link)
    lines = [f"link: {getattr(link, 'name', '?')}"]
    port = getattr(inner, "port_spec", None)
    if port is not None:
        lines.append(f"port: {port if isinstance(port, str) else type(port).__name__}")
    for label, attr in (("adapter", "adapter"), ("bus", "bus")):
        try:
            value = getattr(link, attr)
        except Exception as exc:  # noqa: BLE001 - a crash report must not crash
            value = f"(could not read: {exc})"
        lines.append(f"{label}: {value}")
    if port is not None and isinstance(port, str):
        try:
            from .links.choose import port_name

            lines.append(f"paired name: {port_name(port)}")
        except Exception:  # noqa: BLE001
            pass
    return "\n".join(lines)


def write(exc: BaseException, argv: Optional[Sequence[str]] = None) -> pathlib.Path:
    """Write the crash zip and return its path."""
    from . import __version__, paths

    now = datetime.datetime.now()
    checkout = (paths.REPO / "pyproject.toml").is_file()
    crash = "\n".join([
        "OBDMind crash report",
        f"time: {now.isoformat(timespec='seconds')}",
        f"OBDMind: {__version__} ({'from a checkout' if checkout else 'installed'})",
        f"Python: {platform.python_version()} ({platform.architecture()[0]})",
        f"system: {platform.platform()}",
        f"command: obdmind {' '.join(argv if argv is not None else sys.argv[1:])}",
        f"error: {type(exc).__name__}: {exc}",
        "",
        "".join(traceback.format_exception(type(exc), exc, exc.__traceback__)),
    ])
    files = {
        "README.txt": f"OBDMind crash report, {now:%Y-%m-%d %H:%M}.\n\nPlease email this zip to "
                      f"{DEV_EMAIL}, with a line about what you were doing.\n\n{WHAT_IS_IN_IT}\n",
        "crash.txt": crash,
        "adapter.txt": _adapter_text(),
        "traffic.txt": "\n".join(TRAFFIC) or "No adapter traffic.",
    }
    out = crash_dir()
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"obdmind-crash-{now:%Y%m%d-%H%M%S}.zip"
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for name, text in files.items():
            z.writestr(name, scrub(text))
    return path


def message(path: pathlib.Path) -> str:
    return (f"\nOBDMind stopped: something went wrong inside OBDMind. This is a bug in OBDMind,\n"
            f"not a problem with your vehicle or adapter.\n\n"
            f"A crash report was saved as one file:\n  {path}\n\n"
            f"To get it fixed, email that file to {DEV_EMAIL}, with a line about what you were\n"
            f"doing. Nothing has been sent: you decide.\n\n{WHAT_IS_IN_IT}\n")


def handle(exc: BaseException, argv: Optional[Sequence[str]] = None, say: Any = None) -> int:
    """Save the report, tell the person, show the file in Explorer when someone is at the keyboard."""
    say = say or (lambda s: print(s, file=sys.stderr))
    try:
        path = write(exc, argv)
    except Exception as again:  # noqa: BLE001 - writing the report failed too: show the error itself
        say("".join(traceback.format_exception(type(exc), exc, exc.__traceback__)))
        say(f"(a crash report could not be saved: {again})")
        return 2
    say(message(path))
    if os.name == "nt" and sys.stdin is not None and sys.stdin.isatty() and not os.environ.get("OBDMIND_NO_EXPLORER"):
        import subprocess

        subprocess.Popen(["explorer", f"/select,{path}"])
    return 2

