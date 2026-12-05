"""The link interface every adapter driver implements.

A link moves one diagnostic request (UDS / KWP2000 / OBD-II bytes, without transport framing) to a
module and returns the module's answer. Framing (ISO-TP on CAN, HSFZ or DoIP on Ethernet) is the
link's job; what the bytes mean is the protocol layer's job.
"""

from __future__ import annotations

import abc
import dataclasses
from typing import Any, Dict, FrozenSet, List, Optional, Tuple

from ..errors import LinkError


@dataclasses.dataclass(frozen=True)
class Address:
    """Where a request goes.

    scheme:
      "obd"  functional OBD-II request (CAN 0x7DF); every emissions ECU may answer.
      "can"  physical CAN: tx / rx identifiers (e.g. 0x7E0 / 0x7E8). 29-bit identifiers too
             (0x18DA10F1, answer on 0x18DAF110). ext >= 0: extended addressing with that
             sub-address as the first data byte both ways (Toyota 0x750 + 0x0F).
      "bmw"  BMW logical module address (ecu). On D-CAN this is extended addressing
             (TX 0x6F1, first data byte = ecu, RX 0x600 + ecu, first byte 0xF1); on ENET it is the
             HSFZ / DoIP target address.
    """

    scheme: str
    ecu: int = 0
    tx: int = 0
    rx: int = 0
    ext: int = -1

    @classmethod
    def obd(cls) -> "Address":
        return cls("obd", tx=0x7DF)

    @classmethod
    def can(cls, tx: int, rx: int = -1, ext: int = -1) -> "Address":
        if rx < 0:
            if tx > 0x7FF:  # 29-bit normal fixed addressing: 0x18DA<target><source>, answer swaps them
                rx = (tx & 0xFFFF0000) | ((tx & 0xFF) << 8) | ((tx >> 8) & 0xFF)
            else:
                rx = tx + 8
        return cls("can", tx=tx, rx=rx, ext=ext)

    @property
    def bits29(self) -> bool:
        return self.tx > 0x7FF

    @classmethod
    def bmw(cls, ecu: int) -> "Address":
        return cls("bmw", ecu=ecu, tx=0x6F1, rx=0x600 + ecu)

    def key(self) -> str:
        """Stable text form, used in logs, recordings and simulator scenarios."""
        if self.scheme == "obd":
            return "obd"
        if self.scheme == "can":
            key = f"can:{self.tx:03X}"
            if self.rx != Address.can(self.tx).rx:
                key += f"/{self.rx:03X}"
            if self.ext >= 0:
                key += f".{self.ext:02X}"
            return key
        return f"{self.scheme}:{self.ecu:02X}"

    @classmethod
    def parse(cls, text: str) -> "Address":
        """Inverse of key(): 'obd', 'can:7E0', 'can:7E0/7E8', 'can:750.0F' (sub-address 0x0F),
        'can:18DA10F1' (29-bit), 'bmw:12'."""
        text = text.strip().lower()
        if text == "obd":
            return cls.obd()
        scheme, _, rest = text.partition(":")
        if scheme == "can":
            rest, _, ext = rest.partition(".")
            tx, _, rx = rest.partition("/")
            return cls.can(int(tx, 16), int(rx, 16) if rx else -1, int(ext, 16) if ext else -1)
        if scheme == "bmw":
            return cls.bmw(int(rest, 16))
        raise ValueError(f"unknown address '{text}' (use obd, can:7E0, can:750.0F, can:18DA10F1, bmw:12)")

    def __str__(self) -> str:
        return self.key()


class Link(abc.ABC):
    """An open connection to a vehicle through one adapter."""

    #: Address schemes this link can reach, e.g. {"obd", "can", "bmw"}.
    schemes: FrozenSet[str] = frozenset()
    #: Short name for logs ("mx", "enet", "sim").
    name: str = "link"

    @property
    def announced_vin(self) -> Optional[str]:
        """A VIN the vehicle announced when the link opened (BMW ENET identification), or None."""
        return None

    def battery_voltage(self) -> Optional[float]:
        """The vehicle battery voltage the adapter measures at the OBD port (pin 16), or None
        when the link cannot tell. Asks the adapter only; nothing goes to the vehicle."""
        return None

    @property
    def adapter(self) -> Optional[Dict[str, str]]:
        """Who the adapter is, as far as it says: {"hardware": "OBDLink MX ...", "firmware":
        "STN1155 v4.0.2", "elm": "ELM327 v1.3a", "paired name": "OBDLink MX"} (keys present only
        when known). None when the link has nothing to say (ENET cable, simulator)."""
        return None

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        """The vehicle bus in use once known: {"protocol": "6", "name": "ISO 15765-4 CAN 11-bit
        500 kbps", "can500": True}. can500 is True when modules can be searched for and reached
        beyond generic OBD-II. None while unknown."""
        return None

    @abc.abstractmethod
    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        """Send one request to one module and return its final answer.

        "Response pending" answers (7F xx 78) are waited out by the link. A negative answer is
        returned as bytes, not raised: the protocol layer decides what it means.
        Raises NoResponse when nothing answers, LinkError when the adapter fails.
        """

    def request_all(self, addr: Address, data: bytes, timeout: float = 1.0) -> Dict[str, bytes]:
        """Send a functional request and collect every answer, keyed by responder (e.g. 'can:7E8').
        Links without functional addressing answer like request()."""
        return {addr.key(): self.request(addr, data, timeout)}

    def request_frames(self, addr: Address, data: bytes, listen: List[int],
                       timeout: float = 1.0) -> List[Tuple[int, bytes]]:
        """Send a single-frame request and return every raw CAN frame (id, 8 data bytes) seen on
        addr.rx or on the extra IDs in listen until the timeout: for answers that do not come as
        ISO-TP on the answer ID, such as GMLAN codes (UUDT frames on 0x5xx). Frames on addr.rx keep
        their ISO-TP header byte."""
        raise LinkError(f"{self.name} cannot listen to raw frames")

    def close(self) -> None:  # pragma: no cover - trivial
        pass

    def __enter__(self) -> "Link":
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()
