"""Generic OBD-II (SAE J1979 / ISO 15031-5) over functional addressing: works on any compliant
vehicle without knowing its make."""

from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional

from ..errors import LinkError, ObdMindError
from ..links.base import Address, Link
from . import dtc as dtcmod
from . import j1979
from .j1979 import PIDS, decode  # noqa: F401  (kept importable from here)


def is_can(link: Link) -> bool:
    """Whether generic OBD-II runs on CAN (ISO 15765-4): mode 06 then has the CAN format and
    mode 05 is not used. An unknown bus counts as CAN, the norm since 2008."""
    bus = getattr(link, "bus", None) or {}
    proto = str(bus.get("protocol") or "")
    return not proto or proto in ("6", "7", "8", "9")


MODE09 = {0x04: "calibration ids", 0x06: "calibration verification numbers", 0x0A: "ecu name",
          0x08: "in-use performance", 0x0B: "in-use performance"}


class Obd2:
    def __init__(self, link: Link, timeout: float = 1.0) -> None:
        self.link, self.timeout, self.addr = link, timeout, Address.obd()

    def _all(self, req: bytes) -> Dict[str, bytes]:
        return self.link.request_all(self.addr, req, self.timeout)

    def supported_pids(self, mode: int = 0x01, frame: int = 0) -> Dict[str, List[int]]:
        """PIDs each ECU supports, from the bitmaps at PID 00, 20, 40... (mode 01: live data;
        mode 02: freeze frame number `frame`, whose answers repeat the frame byte)."""
        out: Dict[str, List[int]] = {}
        tail = bytes([frame]) if mode == 0x02 else b""
        start = 2 + len(tail)
        base = 0x00
        while True:
            try:
                answers = self._all(bytes([mode, base]) + tail)
            except LinkError:
                break
            more = False
            for ecu, a in answers.items():
                if len(a) >= start + 4 and a[0] == mode + 0x40 and a[1] == base:
                    mask = struct.unpack(">I", a[start:start + 4])[0]
                    out.setdefault(ecu, []).extend(base + i for i in range(1, 33) if mask & (1 << (32 - i)))
                    more |= bool(mask & 1)
            if not more or base >= 0xC0:
                break
            base += 0x20
        return out

    def read_pid(self, pid: int) -> Dict[str, Any]:
        out: Dict[str, Any] = {}
        for ecu, a in self._all(bytes([0x01, pid])).items():
            if len(a) >= 3 and a[0] == 0x41 and a[1] == pid:
                d = decode(pid, a[2:])
                out[ecu] = {"name": d["name"], "value": d["value"], "unit": d["unit"]}
        return out

    def freeze_frames(self, frame: int = 0) -> List[Dict[str, Any]]:
        """Mode 02: the values an ECU saved when it stored a code (freeze frame 0, the one
        J1979 requires). One entry per ECU holding a frame:
        {"ecu", "frame", "code", "raw", "values": [decode(), ...]}, values in metric units.
        Only PIDs in PIDS are read: unknown ones would show as bare hex. [] when no ECU holds one
        (also when none answers: many ECUs say NO DATA rather than an empty bitmap)."""
        supported = self.supported_pids(0x02, frame)
        if not supported:
            return []
        frames: Dict[str, Dict[str, Any]] = {}
        try:   # PID 02: the code that caused the frame; 0000 means no frame is stored
            answers = self._all(bytes([0x02, 0x02, frame]))
        except LinkError:
            answers = {}
        for ecu, a in answers.items():
            if len(a) >= 5 and a[0] == 0x42 and a[1] == 0x02 and (a[3] or a[4]):
                frames[ecu] = {"ecu": ecu, "frame": frame, "code": dtcmod.sae(a[3], a[4]),
                               "raw": f"{a[3]:02X}{a[4]:02X}", "values": []}
        wanted = sorted({p for ecu, pids in supported.items() if ecu in frames for p in pids if p in PIDS})
        for pid in wanted:     # functional requests: one per PID answers every ECU at once
            try:
                answers = self._all(bytes([0x02, pid, frame]))
            except LinkError:
                continue
            for ecu, a in answers.items():
                if ecu in frames and len(a) >= 4 and a[0] == 0x42 and a[1] == pid and a[2] == frame:
                    frames[ecu]["values"].append(decode(pid, a[3:]))
        return [frames[e] for e in sorted(frames)]

    def readiness(self) -> Dict[str, Any]:
        """Readiness monitors per ECU (PID 01 since codes were cleared, PID 41 this drive cycle);
        see j1979.readiness. ECUs without PID 01 are left out."""
        try:
            a01 = self._all(bytes([0x01, 0x01]))
        except LinkError:
            return {}
        try:
            a41 = self._all(bytes([0x01, 0x41]))
        except LinkError:
            a41 = {}
        out = {}
        for ecu, a in sorted(a01.items()):
            if len(a) >= 6 and a[:2] == b"\x41\x01":
                b = a41.get(ecu) or b""
                out[ecu] = j1979.readiness(a[2:6], b[2:6] if len(b) >= 6 and b[:2] == b"\x41\x41" else None)
        return out

    def monitor_tests(self) -> List[Dict[str, Any]]:
        """Mode 06 on CAN: every test result of every monitor the ECUs support, each
        {"ecu", "mid", "monitor", "tid", "test", "value", "min", "max", "unit", "passed"}."""
        supported = self.supported_pids(0x06)
        mids = sorted({m for v in supported.values() for m in v if m % 0x20})
        tests: List[Dict[str, Any]] = []
        for mid in mids:
            try:
                answers = self._all(bytes([0x06, mid]))
            except LinkError:
                continue
            for ecu, a in sorted(answers.items()):
                if mid in supported.get(ecu, []):
                    tests += [{"ecu": ecu, **t} for t in j1979.parse_mode06(a)]
        return tests

    def o2_tests(self) -> List[Dict[str, Any]]:
        """Mode 05 (older buses only): O2 sensor test results, same fields as monitor_tests.
        Sensors from PID 13 (or 1D); stops early when the first sensor answers nothing."""
        sensors, four = [1, 2], False
        for pid in (0x13, 0x1D):
            try:
                answers = self._all(bytes([0x01, pid]))
            except LinkError:
                continue
            bits = [a[2] for a in answers.values() if len(a) >= 3 and a[:2] == bytes([0x41, pid])]
            if bits:
                sensors, four = [b + 1 for b in range(8) if bits[0] & (1 << b)], pid == 0x1D
                break
        tests: List[Dict[str, Any]] = []
        for n, o2s in enumerate(sensors):
            if n and not tests:
                break
            for tid in range(0x01, 0x0B):
                try:
                    answers = self._all(bytes([0x05, tid, o2s]))
                except LinkError:
                    continue
                for ecu, a in sorted(answers.items()):
                    t = j1979.parse_mode05(a, four)
                    if t:
                        tests.append({"ecu": ecu, **t})
        return tests

    def current_data(self) -> Dict[str, Any]:
        """One reading of every mode 01 PID each ECU supports and PIDS can decode:
        {"values": {ecu: [decode(), ...]}, "other_supported": {ecu: ["A0", ...]}} (supported but
        not decoded)."""
        supported = self.supported_pids(0x01)
        values: Dict[str, List[Dict[str, Any]]] = {ecu: [] for ecu in sorted(supported)}
        for pid in sorted({p for v in supported.values() for p in v if p in PIDS}):
            try:
                answers = self._all(bytes([0x01, pid]))
            except LinkError:
                continue
            for ecu, a in answers.items():
                if ecu in values and pid in supported[ecu] and len(a) >= 3 and a[:2] == bytes([0x41, pid]):
                    values[ecu].append(decode(pid, a[2:]))
        other = {ecu: [f"{p:02X}" for p in v if p % 0x20 and p not in PIDS and p not in (0x01, 0x41)]
                 for ecu, v in sorted(supported.items())}
        return {"values": values, "other_supported": {e: v for e, v in other.items() if v}}

    def vehicle_info(self) -> Dict[str, Dict[str, Any]]:
        """Mode 09 per ECU: calibration ids, verification numbers, ECU name, in-use performance."""
        out: Dict[str, Dict[str, Any]] = {}
        for pid, key in MODE09.items():
            try:
                answers = self._all(bytes([0x09, pid]))
            except LinkError:
                continue
            for ecu, a in sorted(answers.items()):
                v = j1979.parse_mode09(pid, a)
                if v:
                    out.setdefault(ecu, {})[key] = v
        return out

    def report_data(self, can: bool = True) -> Dict[str, Any]:
        """Every generic OBD-II read beyond codes and freeze frames, for the report. A part that
        fails is left out with "<part>_error"; parts that do not apply to the bus are None."""
        out: Dict[str, Any] = {"can": can}
        parts = (("readiness", self.readiness), ("monitor_tests", self.monitor_tests if can else None),
                 ("o2_tests", None if can else self.o2_tests), ("current_data", self.current_data),
                 ("vehicle_info", self.vehicle_info))
        for key, fn in parts:
            if fn is None:
                out[key] = None
                continue
            try:
                out[key] = fn()
            except ObdMindError as exc:
                out[f"{key}_error"] = str(exc)
        return out

    def mil_status(self) -> Dict[str, Any]:
        out = {}
        for ecu, a in self._all(bytes([0x01, 0x01])).items():
            if len(a) >= 3 and a[0] == 0x41:
                out[ecu] = {"mil_on": bool(a[2] & 0x80), "dtc_count": a[2] & 0x7F}
        return out

    def read_dtcs(self) -> List[dtcmod.Dtc]:
        """Stored (03), pending (07) and permanent (0A) codes from every emissions ECU."""
        found: List[dtcmod.Dtc] = []
        for mode in (0x03, 0x07, 0x0A):
            try:
                answers = self._all(bytes([mode]))
            except LinkError:
                continue
            for ecu, a in answers.items():
                for d in dtcmod.parse_obd_mode(mode, a) or []:
                    d.module = ecu
                    found.append(d)
        return found

    def vin(self) -> Optional[str]:
        try:
            answers = self._all(bytes([0x09, 0x02]))
        except LinkError:
            return None
        for a in answers.values():
            if len(a) >= 20 and a[0] == 0x49 and a[1] == 0x02:
                return bytes(b for b in a[3:20] if 0x20 <= b <= 0x7E).decode("ascii").strip() or None
        return None

    def clear_dtcs(self) -> Dict[str, bytes]:
        """Mode 04: clears codes and readiness monitors. Needs an approved plan (safety.py)."""
        return self._all(bytes([0x04]))

