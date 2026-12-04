"""Generic OBD-II (SAE J1979 / ISO 15031-5) over functional addressing: works on any compliant
vehicle without knowing its make."""

from __future__ import annotations

import struct
from typing import Any, Dict, List, Optional

from ..errors import LinkError
from ..links.base import Address, Link
from . import dtc as dtcmod


def _c(d: bytes) -> float:
    return d[0] - 40


PIDS: Dict[int, tuple] = {
    0x04: ("engine load", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x05: ("coolant temperature", "°C", _c),
    0x0B: ("intake manifold pressure", "kPa", lambda d: d[0]),
    0x0C: ("engine speed", "rpm", lambda d: ((d[0] << 8) | d[1]) / 4),
    0x0D: ("vehicle speed", "km/h", lambda d: d[0]),
    0x0F: ("intake air temperature", "°C", _c),
    0x11: ("throttle position", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x1F: ("run time since start", "s", lambda d: (d[0] << 8) | d[1]),
    0x21: ("distance with MIL on", "km", lambda d: (d[0] << 8) | d[1]),
    0x2F: ("fuel level", "%", lambda d: round(d[0] * 100 / 255, 1)),
    0x31: ("distance since codes cleared", "km", lambda d: (d[0] << 8) | d[1]),
    0x42: ("control module voltage", "V", lambda d: ((d[0] << 8) | d[1]) / 1000),
    0x46: ("ambient air temperature", "°C", _c),
}


class Obd2:
    def __init__(self, link: Link, timeout: float = 1.0) -> None:
        self.link, self.timeout, self.addr = link, timeout, Address.obd()

    def _all(self, req: bytes) -> Dict[str, bytes]:
        return self.link.request_all(self.addr, req, self.timeout)

    def supported_pids(self) -> Dict[str, List[int]]:
        out: Dict[str, List[int]] = {}
        base = 0x00
        while True:
            try:
                answers = self._all(bytes([0x01, base]))
            except LinkError:
                break
            more = False
            for ecu, a in answers.items():
                if len(a) >= 6 and a[0] == 0x41 and a[1] == base:
                    mask = struct.unpack(">I", a[2:6])[0]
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
                name, unit, fn = PIDS.get(pid, (f"PID {pid:02X}", "", None))
                try:
                    value = fn(a[2:]) if fn else a[2:].hex(" ").upper()
                except IndexError:
                    value = a[2:].hex(" ").upper()
                out[ecu] = {"name": name, "value": value, "unit": unit}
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

