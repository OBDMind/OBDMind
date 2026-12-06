"""Simulated vehicle and record / replay, so everything above the link runs without a vehicle.

Scenario file (YAML or JSON):

    name: demo car
    vin: WBAXXXXXXXXXXXXXX
    modules:
      can:7E0:                       # answers physical 0x7E0 and functional OBD requests as can:7E8
        "01 00": "41 00 BE 3E A8 13"
        "03":    "43 02 01 33 04 20"
      bmw:12:
        "22 F1 90": "62 F1 90 57 42 41 ..."

Requests not listed get a realistic negative answer (7F <sid> 31 for a known service, 7F <sid> 11
otherwise). Addresses not listed do not answer.
"""

from __future__ import annotations

import datetime
import json
import pathlib
from typing import Any, Dict, List, Optional, Tuple

from ..errors import LinkError, NoResponse
from .base import Address, Link


def _hex(text: str) -> bytes:
    return bytes.fromhex(str(text).replace(" ", ""))


class SimLink(Link):
    name = "sim"
    schemes = frozenset({"obd", "can", "bmw"})

    def __init__(self, modules: Dict[str, Dict[bytes, bytes]], vin: str = "", title: str = "",
                 frames: Optional[Dict[str, Dict[bytes, List[Tuple[int, bytes]]]]] = None) -> None:
        self.modules = modules
        self.frames = frames or {}
        self.vin = vin
        self.title = title
        self.log: list = []
        self.announce = False       # scenario 'announce_vin: true': the VIN comes with the connection, like ENET
        self.battery: Optional[float] = None   # scenario 'battery_v': what the adapter would measure

    @property
    def announced_vin(self) -> Optional[str]:
        return self.vin if self.announce else None

    def battery_voltage(self) -> Optional[float]:
        return float(self.battery) if self.battery is not None else None

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        return {"protocol": "6", "name": "ISO 15765-4 CAN 11-bit 500 kbps (simulated)", "can500": True}

    @classmethod
    def from_file(cls, path: str | pathlib.Path) -> "SimLink":
        path = pathlib.Path(path)
        text = path.read_text(encoding="utf-8")
        if path.suffix in (".yaml", ".yml"):
            import yaml

            doc = yaml.safe_load(text)
        elif path.suffix == ".jsonl":
            return cls.from_recording(path)
        else:
            doc = json.loads(text)
        mods: Dict[str, Dict[bytes, bytes]] = {}
        frames: Dict[str, Dict[bytes, List[Tuple[int, bytes]]]] = {}
        for k, v in (doc.get("modules") or {}).items():
            key = Address.parse(k).key()
            mods[key] = {}
            for q, a in (v or {}).items():
                if isinstance(a, list):   # raw frames answer: ["541: 81 B1 09 00 19", ...]
                    frames.setdefault(key, {})[_hex(q)] = [
                        (int(f.split(":")[0], 16), _hex(f.split(":", 1)[1])) for f in a]
                else:
                    mods[key][_hex(q)] = _hex(a)
        link = cls(mods, doc.get("vin", ""), doc.get("name", path.stem), frames)
        link.announce = bool(doc.get("announce_vin"))
        link.remember_writes = bool(doc.get("remember_writes"))
        link.battery = doc.get("battery_v")
        return link

    @classmethod
    def from_recording(cls, path: str | pathlib.Path) -> "SimLink":
        """Replay a RecordingLink file: every recorded answer becomes a scenario entry."""
        mods: Dict[str, Dict[bytes, bytes]] = {}
        frames: Dict[str, Dict[bytes, List[Tuple[int, bytes]]]] = {}
        for line in pathlib.Path(path).read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            ev = json.loads(line)
            answers = ev.get("answers") or {}
            if answers and all("#" in r for r in answers):   # raw frames (request_frames)
                frames.setdefault(ev["addr"], {})[_hex(ev["request"])] = [
                    (int(r.split("#")[0][4:], 16), _hex(a)) for r, a in answers.items()]
                mods.setdefault(ev["addr"], {})
                continue
            for responder, ans in answers.items():
                key = ev["addr"] if ev["addr"] != "obd" else _sender_to_module(responder)
                mods.setdefault(key, {})[_hex(ev["request"])] = _hex(ans)
        return cls(mods, title=f"replay of {pathlib.Path(path).name}", frames=frames)

    def _answer(self, table: Dict[bytes, bytes], data: bytes) -> bytes:
        if data in table:
            if getattr(self, "remember_writes", False) and data[0] == 0x2E and len(data) > 3:
                table[bytes([0x22]) + data[1:3]] = bytes([0x62]) + data[1:]
            return table[data]
        if (getattr(self, "remember_writes", False) and len(data) > 3 and data[0] == 0x2E
                and bytes([0x22]) + data[1:3] in table):
            # a scenario that keeps what is written (remember_writes: true): any write to an
            # identifier the module can read is accepted, and reading it back shows the new value
            table[bytes([0x22]) + data[1:3]] = bytes([0x62]) + data[1:]
            return bytes([0x6E]) + data[1:3]
        if len(data) > 2 and data[0] == 0x01 and not getattr(self, "single_pid_only", False):
            # several PIDs in one request (CAN): the ECU answers those it has, in one message
            parts = [table.get(bytes([0x01, p])) for p in data[1:]]
            parts = [p for p in parts if p and p[0] == 0x41]
            if parts:
                return bytes([0x41]) + b"".join(p[1:] for p in parts)
        if data == bytes([0x3E, 0x00]):
            return bytes([0x7E, 0x00])  # every module that exists answers TesterPresent
        known = any(q[:1] == data[:1] for q in table)
        return bytes([0x7F, data[0], 0x31 if known else 0x11])

    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        if addr.scheme == "obd":
            answers = self.request_all(addr, data, timeout)
            return answers[min(answers)]
        table = self.modules.get(addr.key())
        if table is None:
            raise NoResponse(f"{addr}: no response")
        ans = self._answer(table, data)
        self.log.append((addr.key(), data, ans))
        return ans

    def request_frames(self, addr: Address, data: bytes, listen: List[int],
                       timeout: float = 1.0) -> List[Tuple[int, bytes]]:
        table = self.frames.get(addr.key(), {})
        if data in table:
            self.log.append((addr.key(), data, table[data]))
            return [(i, f) for i, f in table[data] if i == addr.rx or i in listen]
        ans = self.request(addr, data, timeout)
        return [(addr.rx, bytes([len(ans)]) + ans)]

    def request_all(self, addr: Address, data: bytes, timeout: float = 1.0) -> Dict[str, bytes]:
        if addr.scheme != "obd":
            return {addr.key(): self.request(addr, data, timeout)}
        out: Dict[str, bytes] = {}
        for key, table in sorted(self.modules.items()):
            if not key.startswith("can:") or data not in table:
                continue
            a = Address.parse(key)
            if 0x7E0 <= a.tx <= 0x7E7 and a.ext < 0:  # the emissions ECUs answer functional requests
                out[f"can:{a.rx:03X}"] = table[data]
        if not out:
            raise NoResponse("obd: no response")
        self.log.append(("obd", data, out))
        return out


def _sender_to_module(responder: str) -> str:
    """'can:7E8' (an answer to a functional request) -> 'can:7E0' (the module that sent it)."""
    if responder.startswith("can:"):
        return f"can:{int(responder[4:], 16) - 8:03X}"
    return responder


class RecordingLink(Link):
    """Wraps a link and writes every exchange to a JSON-lines file (replayable with SimLink)."""

    def __init__(self, inner: Link, path: str | pathlib.Path) -> None:
        self.inner = inner
        self.name = inner.name
        self.schemes = inner.schemes
        self.path = pathlib.Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        return self.inner.bus

    @property
    def announced_vin(self) -> Optional[str]:
        return self.inner.announced_vin

    @property
    def adapter(self) -> Optional[Dict[str, str]]:
        return self.inner.adapter

    def battery_voltage(self) -> Optional[float]:
        return self.inner.battery_voltage()

    def _write(self, addr: Address, data: bytes, answers: Optional[Dict[str, bytes]], error: str = "") -> None:
        ev: Dict[str, Any] = {"t": datetime.datetime.now().isoformat(timespec="milliseconds"),
                              "addr": addr.key(), "request": data.hex(" ").upper()}
        if answers is not None:
            ev["answers"] = {k: v.hex(" ").upper() for k, v in answers.items()}
        if error:
            ev["error"] = error
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(ev) + "\n")

    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        try:
            ans = self.inner.request(addr, data, timeout)
        except LinkError as exc:
            self._write(addr, data, None, str(exc))
            raise
        self._write(addr, data, {addr.key(): ans})
        return ans

    def request_all(self, addr: Address, data: bytes, timeout: float = 1.0) -> Dict[str, bytes]:
        try:
            ans = self.inner.request_all(addr, data, timeout)
        except LinkError as exc:
            self._write(addr, data, None, str(exc))
            raise
        self._write(addr, data, ans)
        return ans

    def request_frames(self, addr: Address, data: bytes, listen: List[int],
                       timeout: float = 1.0) -> List[Tuple[int, bytes]]:
        try:
            frames = self.inner.request_frames(addr, data, listen, timeout)
        except LinkError as exc:
            self._write(addr, data, None, str(exc))
            raise
        self._write(addr, data, {f"can:{i:03X}#{n}": f for n, (i, f) in enumerate(frames)})
        return frames

    def close(self) -> None:
        self.inner.close()
