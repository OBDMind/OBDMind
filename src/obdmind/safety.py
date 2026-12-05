"""The safety gate between everything above (features, CLI, MCP / AI, UI) and the vehicle.

Every request is classified by its service byte:
  read   passes freely (OBD modes 01-03/05-07/09/0A, UDS 22/19/3E, KWP 1A/18/21, ...)
  change needs an approved plan (clear codes, writes, routines, session or security changes,
         resets, anything not known to be read-only)

GuardedLink wraps a link and refuses every "change" request unless it is one of the exact
requests of the plan currently being run (plans.py). An AI agent can therefore read anything,
and can propose changes as a plan, but cannot change the vehicle until a person approves.
Every request, allowed or refused, goes to the audit log.
"""

from __future__ import annotations

import contextlib
import datetime
import json
import os
import pathlib
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

from . import crash
from .errors import NotAllowed
from .links.base import Address, Link

# Service bytes that only read. OBD-II modes are 0x01-0x0A; UDS / KWP services are 0x10 and up.
READ_SERVICES = {
    0x01, 0x02, 0x03, 0x05, 0x06, 0x07, 0x09, 0x0A,   # OBD-II (0x04 clear and 0x08 control excluded)
    0x12,                                               # KWP readFreezeFrameData
    0x17,                                               # KWP readStatusOfDTC
    0x18,                                               # KWP readDTCByStatus
    0x19,                                               # UDS ReadDTCInformation
    0x1A,                                               # KWP readEcuIdentification
    0x21,                                               # KWP readDataByLocalIdentifier
    0x22,                                               # UDS ReadDataByIdentifier
    0x3E,                                               # TesterPresent
    0xA9,                                               # GMLAN ReadDiagnosticInformation (codes)
}


def is_read_only(data: bytes) -> bool:
    if not data:
        return False
    if data[0] == 0x3E:
        return len(data) == 1 or data[1] in (0x00, 0x80)
    return data[0] in READ_SERVICES


def default_audit_path() -> pathlib.Path:
    return pathlib.Path(os.environ.get("OBDMIND_HOME", pathlib.Path.home() / ".obdmind")) / "audit.jsonl"


class AuditLog:
    def __init__(self, path: Optional[pathlib.Path] = None) -> None:
        self.path = path or default_audit_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)

    def write(self, event: str, **fields: object) -> None:
        rec = {"t": datetime.datetime.now().isoformat(timespec="milliseconds"), "event": event, **fields}
        with self.path.open("a", encoding="utf-8") as f:
            f.write(json.dumps(rec, default=str) + "\n")


class GuardedLink(Link):
    """A link that only lets "change" requests through while an approved plan is running."""

    def __init__(self, inner: Link, audit: Optional[AuditLog] = None) -> None:
        self.inner = inner
        self.name = inner.name
        self.schemes = inner.schemes
        self.audit = audit or AuditLog()
        self._allowed: Set[Tuple[str, bytes]] = set()
        self._plan_id: Optional[str] = None

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        return self.inner.bus

    def _trace(self, addr: Address, data: bytes, answer: str) -> None:
        link = self.inner
        while link is not None:
            if getattr(link, "traces_itself", False):
                return
            link = getattr(link, "inner", None)
        crash.note(self.name, f"{data.hex(' ').upper()} to {addr.key()}", answer)

    @property
    def announced_vin(self) -> Optional[str]:
        return self.inner.announced_vin

    @property
    def adapter(self) -> Optional[Dict[str, str]]:
        return self.inner.adapter

    def battery_voltage(self) -> Optional[float]:
        return self.inner.battery_voltage()

    @contextlib.contextmanager
    def authorize(self, plan_id: str, requests: Set[Tuple[str, bytes]]) -> Iterator[None]:
        """Allow exactly these (address key, request bytes) pairs for the duration of the block.
        Only plans.run_plan calls this, after checking the plan was approved."""
        self._allowed, self._plan_id = set(requests), plan_id
        try:
            yield
        finally:
            self._allowed, self._plan_id = set(), None

    def _gate(self, addr: Address, data: bytes) -> str:
        if is_read_only(data):
            return "read"
        if (addr.key(), bytes(data)) in self._allowed:
            return f"plan {self._plan_id}"
        self.audit.write("refused", addr=addr.key(), request=data.hex(" ").upper())
        raise NotAllowed(
            f"{data[:1].hex().upper()} to {addr} changes the vehicle: it needs a plan approved by a "
            f"person (obdmind plan run <file>)")

    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        why = self._gate(addr, data)
        try:
            ans = self.inner.request(addr, data, timeout)
        except Exception as exc:
            self.audit.write("error", addr=addr.key(), request=data.hex(" ").upper(), why=why, error=str(exc))
            self._trace(addr, data, f"error: {exc}")
            raise
        self._trace(addr, data, ans.hex(" ").upper())
        if why != "read":
            self.audit.write("change", addr=addr.key(), request=data.hex(" ").upper(),
                             answer=ans.hex(" ").upper(), why=why)
        return ans

    def request_all(self, addr: Address, data: bytes, timeout: float = 1.0) -> Dict[str, bytes]:
        why = self._gate(addr, data)
        try:
            ans = self.inner.request_all(addr, data, timeout)
        except Exception as exc:
            self.audit.write("error", addr=addr.key(), request=data.hex(" ").upper(), why=why, error=str(exc))
            self._trace(addr, data, f"error: {exc}")
            raise
        self._trace(addr, data, " | ".join(f"{k}: {v.hex(' ').upper()}" for k, v in ans.items()))
        if why != "read":
            self.audit.write("change", addr=addr.key(), request=data.hex(" ").upper(),
                             answers={k: v.hex(" ").upper() for k, v in ans.items()}, why=why)
        return ans

    def request_frames(self, addr: Address, data: bytes, listen: List[int],
                       timeout: float = 1.0) -> List[Tuple[int, bytes]]:
        why = self._gate(addr, data)
        if why != "read":
            raise NotAllowed("raw frame requests are for reads only")
        return self.inner.request_frames(addr, data, listen, timeout)

    def close(self) -> None:
        self.inner.close()
