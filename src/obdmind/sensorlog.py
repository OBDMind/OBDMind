"""Recording sensors to a CSV file (obdmind log): chosen sensors, read over and over for a set time
(or until Ctrl+C), one row per reading with a time stamp. Read-only: generic OBD-II mode 01.

A sensor is a name, what it is, its unit, and how to read it. Today every sensor is a generic
OBD-II PID (protocols/j1979.py: SENSOR_NAMES, BASIC); manufacturer sensors from profiles can be
added later as another source of Sensor entries without changing the recorder.

Speed: on CAN one request asks the ECU for up to 6 PIDs at once, so the basic set takes a few
requests per row instead of one per sensor. ECUs that refuse it, and the older buses, are read one
PID at a time. Each ECU is asked directly (physical address), not every ECU at once.
"""

from __future__ import annotations

import csv
import dataclasses
import datetime
import pathlib
import re
import time
from typing import Any, Callable, Dict, List, Optional

from . import paths, units
from .errors import LinkError, ObdMindError
from .links.base import Address, Link
from .protocols import j1979
from .protocols.obd2 import Obd2, is_can

MULTI = 6            # PIDs per request on CAN (ISO 15765-4 allows up to 6)
GIVE_UP = 10         # rows in a row with no answer at all: the vehicle stopped answering
SIM_EVERY = 0.1      # the simulator answers at once: pace it like a real adapter


@dataclasses.dataclass
class Sensor:
    name: str          # what people type, and the CSV column
    label: str         # what it is
    unit: str          # the vehicle's (metric) unit; the CSV follows the units setting
    pid: int
    ecu: str           # the answering ECU, e.g. "can:7E8"

    def column(self) -> str:
        unit = units.show(1.0, self.unit)[1] if self.unit else ""
        return f"{self.name} ({unit})" if unit and unit != self.name else self.name


def available(link: Link) -> List[Sensor]:
    """Every sensor the vehicle says it supports (mode 01 bitmaps) and OBDMind decodes. A PID
    several ECUs support is read from the first (the engine computer answers first)."""
    supported = Obd2(link).supported_pids(0x01)
    out: List[Sensor] = []
    seen = set()
    for ecu in sorted(supported):
        for pid in sorted(supported[ecu]):
            name = j1979.SENSOR_NAMES.get(pid)
            if name and pid in j1979.PIDS and name not in seen:
                seen.add(name)
                label, unit, _ = j1979.PIDS[pid]
                out.append(Sensor(name, label, unit, pid, ecu))
    return out


def resolve(wanted: Optional[str], avail: List[Sensor]) -> List[Sensor]:
    """'' or 'basic': the basic set (those supported); 'all': every supported sensor; otherwise a
    comma list of names or PID numbers (hex, e.g. 0C or 5c)."""
    by_name = {s.name: s for s in avail}
    by_pid = {s.pid: s for s in avail}
    w = (wanted or "basic").strip().lower()
    if w == "basic":
        chosen = [by_name[n] for n in j1979.BASIC if n in by_name]
    elif w == "all":
        chosen = list(avail)
    else:
        chosen = []
        names = {v: k for k, v in j1979.SENSOR_NAMES.items()}
        for item in (x.strip() for x in w.split(",") if x.strip()):
            pid = names.get(item)
            if pid is None and re.fullmatch(r"(0x)?[0-9a-f]{1,2}", item):
                pid = int(item, 16)
            if pid is None:
                raise ObdMindError(f"no sensor '{item}': see the names with obdmind log --list")
            if pid not in by_pid:
                raise ObdMindError(f"'{item}' is not supported by this vehicle (obdmind log --list shows "
                                   "what it supports)")
            if by_pid[pid] not in chosen:
                chosen.append(by_pid[pid])
    if not chosen:
        raise ObdMindError("none of these sensors is supported by this vehicle")
    return chosen


def physical(ecu: str) -> Address:
    """The address to ask one ECU directly: 'can:7E8' -> 7E0, 'can:18DAF110' -> 18DA10F1."""
    if ecu.startswith("can:"):
        rx = int(ecu[4:], 16)
        if rx > 0x7FF:
            return Address.can((rx & 0xFFFF0000) | ((rx & 0xFF) << 8) | ((rx >> 8) & 0xFF))
        return Address.can(rx - 8)
    return Address.obd()


class Reader:
    """Reads one row: every sensor once, as few requests as the ECUs allow."""

    def __init__(self, link: Link, sensors: List[Sensor], can: Optional[bool] = None) -> None:
        self.link, self.sensors = link, sensors
        self.can = is_can(link) if can is None else can
        self.multi: Dict[str, bool] = {}            # per ECU: does it take several PIDs at once
        self.requests = 0

    def _ask(self, ecu: str, pids: List[int]) -> Dict[int, bytes]:
        self.requests += 1
        addr = physical(ecu) if self.can else Address.obd()
        try:
            if addr.scheme == "obd":
                ans = self.link.request_all(addr, bytes([0x01] + pids), 1.0).get(ecu, b"")
            else:
                ans = self.link.request(addr, bytes([0x01] + pids), 1.0)
        except LinkError:
            return {}
        return j1979.parse_multi(ans)

    def row(self) -> Dict[str, Any]:
        values: Dict[str, Any] = {}
        groups: Dict[str, List[Sensor]] = {}
        for s in self.sensors:
            groups.setdefault(s.ecu, []).append(s)
        for ecu, group in groups.items():
            pids = [s.pid for s in group]
            got: Dict[int, bytes] = {}
            if self.can and self.multi.get(ecu, True) and len(pids) > 1:
                for i in range(0, len(pids), MULTI):
                    chunk = pids[i:i + MULTI]
                    part = self._ask(ecu, chunk)
                    if len(chunk) > 1 and ecu not in self.multi:
                        self.multi[ecu] = len(part) > 1
                        if not self.multi[ecu]:        # refused several at once: one by one from now
                            part = {}
                            for p in chunk:
                                part.update(self._ask(ecu, [p]))
                    got.update(part)
            else:
                for p in pids:
                    got.update(self._ask(ecu, [p]))
            for s in group:
                if s.pid in got:
                    values[s.name] = j1979.decode(s.pid, got[s.pid])["value"]
        return values


def _seconds(text: Optional[str]) -> Optional[float]:
    """'90', '90s', '10m', '1h', '1.5m' -> seconds."""
    if not text:
        return None
    m = re.fullmatch(r"\s*(\d+(?:\.\d+)?)\s*([smh]?)\s*", text.lower())
    if not m:
        raise ObdMindError(f"cannot read the time '{text}' (examples: 90s, 10m, 1h)")
    return float(m.group(1)) * {"": 1, "s": 1, "m": 60, "h": 3600}[m.group(2)]


def default_path(vehicle: str) -> pathlib.Path:
    slug = re.sub(r"[^a-z0-9]+", "-", (vehicle or "vehicle").lower()).strip("-")[:60] or "vehicle"
    return paths.logs_dir() / f"{slug}-{datetime.datetime.now():%Y%m%d-%H%M%S}.csv"


def record(link: Link, sensors: List[Sensor], out: pathlib.Path, duration: Optional[float] = None,
           every: Optional[float] = None, progress: Optional[Callable[[str], None]] = None,
           max_rows: Optional[int] = None, stop: Any = None) -> Dict[str, Any]:
    """Read the sensors until `duration` seconds have passed (None: until Ctrl+C, or until `stop`,
    a threading.Event, is set), writing one CSV row per reading. Each row is written at once, so
    stopping keeps everything read so far."""
    reader = Reader(link, sensors)
    if every is None and getattr(link, "name", "") == "sim":
        every = SIM_EVERY
    out.parent.mkdir(parents=True, exist_ok=True)
    rows, empty, why = 0, 0, "time is up" if duration else "stopped"
    t0 = time.monotonic()
    with out.open("w", newline="", encoding="utf-8-sig") as f:   # the BOM lets Excel read ° and µ
        w = csv.writer(f)
        w.writerow(["time", "elapsed_s"] + [s.column() for s in sensors])
        f.flush()
        try:
            while True:
                start = time.monotonic()
                if duration is not None and start - t0 >= duration:
                    break
                if max_rows is not None and rows >= max_rows:
                    break
                if stop is not None and stop.is_set():
                    why = "stopped"
                    break
                stamp = datetime.datetime.now()
                values = reader.row()
                cells = []
                for s in sensors:
                    v = values.get(s.name)
                    if v is not None:
                        v = units.show(v, s.unit)[0]
                        if isinstance(v, float) and v.is_integer():
                            v = int(v)
                    cells.append("" if v is None else v)
                w.writerow([stamp.strftime("%Y-%m-%d %H:%M:%S.%f")[:-3], f"{start - t0:.3f}"] + cells)
                f.flush()
                rows += 1
                empty = 0 if values else empty + 1
                if empty >= GIVE_UP:
                    why = "the vehicle stopped answering (ignition off?)"
                    break
                if progress:
                    left = f" of {_clock(duration)}" if duration else ""
                    progress(f"recording: {rows} rows, {_clock(time.monotonic() - t0)}{left}, "
                             f"{rows / max(time.monotonic() - t0, 1e-6):.1f} rows/s (Ctrl+C to stop)")
                if every:
                    time.sleep(max(0.0, every - (time.monotonic() - start)))
        except KeyboardInterrupt:
            why = "stopped with Ctrl+C"
    return {"path": str(out), "rows": rows, "seconds": round(time.monotonic() - t0, 1), "why": why,
            "sensors": [s.name for s in sensors], "requests": reader.requests,
            "multi": {e: m for e, m in reader.multi.items()}}


def _clock(seconds: Optional[float]) -> str:
    s = int(seconds or 0)
    return f"{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}" if s >= 3600 else f"{s // 60}:{s % 60:02d}"
