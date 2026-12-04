"""GMLAN (GM Global A, roughly 2006-2019 GM vehicles): the GM services UDS / KWP do not cover.

Verified on a 2018 Chevrolet Corvette (C7) through an OBDLink MX:
  TesterPresent   3E           -> 7E                  (3E 00 gets 7F 3E 12)
  Identification  1A <id>      -> 5A <id> <data>      (part numbers: 4 bytes, read as a decimal number)
  Trouble codes   A9 81 <mask> -> answers as UUDT frames on 0x500 + the low byte of the answer ID
                  (0x541 for a module answering on 0x641), one code per frame:
                  81 <hi> <lo> <failure type> <status>, ending with 81 00 00 00 <xx>.
  Clear codes     04           -> 44                  (cleared B3109 from the C7 body control module)

Requests go physically on the module's own ID (0x241 etc., answers on 0x641 = +0x400; the engine
on 0x7E0 / 0x7E8). GM Global B (about 2020 on) uses UDS instead.
"""

from __future__ import annotations

from typing import Dict, List

from ..errors import NegativeResponse, NoResponse
from ..links.base import Address, Link
from . import dtc as dtcmod
from .uds import NRC, check

# Identification reads (names as opendbc documents them)
IDENT = {
    0xC0: "boot software part number", 0xC1: "software module 1", 0xC2: "software module 2",
    0xC3: "software module 3", 0xCB: "end model part number", 0xCC: "base model part number",
    0xDB: "end model alpha code", 0xDC: "base model alpha code", 0x9C: "XML data file part number",
    0x9B: "XML config compatibility id",
}
DTC_MASK = 0x12   # the status mask that returned the stored code on the C7


def uudt_id(addr: Address) -> int:
    return 0x500 | (addr.rx & 0xFF)


def part_number(data: bytes) -> str:
    """4-byte GM part numbers read as a decimal number; text otherwise."""
    if len(data) == 4 and data != b"\xff\xff\xff\xff":
        return str(int.from_bytes(data, "big"))
    text = "".join(chr(c) for c in data if 0x20 <= c <= 0x7E).strip()
    return text or data.hex(" ").upper()


def parse_a9(frames: List[bytes]) -> List[dtcmod.Dtc]:
    """UUDT frames of an A9 81 answer -> codes (the all-zero frame ends the list)."""
    out = []
    for f in frames:
        if len(f) < 5 or f[0] != 0x81:
            continue
        hi, lo, ft, st = f[1], f[2], f[3], f[4]
        if hi == 0 and lo == 0 and ft == 0:
            break
        out.append(dtcmod.Dtc(f"{dtcmod.sae(hi, lo)}-{ft:02X}", f"{hi:02X}{lo:02X}{ft:02X}", "gmlan a9", st))
    return out


class Gmlan:
    """GMLAN client for one module."""

    def __init__(self, link: Link, addr: Address, timeout: float = 1.0) -> None:
        self.link, self.addr, self.timeout = link, addr, timeout

    def send(self, req: bytes, timeout: float | None = None) -> bytes:
        return check(req, self.link.request(self.addr, req, timeout or self.timeout))

    def tester_present(self) -> bytes:
        return self.send(bytes([0x3E]))

    def read_ident(self, ident: int) -> bytes:
        return self.send(bytes([0x1A, ident]))[2:]

    def ident(self) -> Dict[str, str]:
        out = {}
        for i, name in IDENT.items():
            try:
                out[f"1A {i:02X} {name}"] = part_number(self.read_ident(i))
            except (NegativeResponse, NoResponse):
                continue
        return out

    def read_dtcs(self, mask: int = DTC_MASK) -> List[dtcmod.Dtc]:
        req = bytes([0xA9, 0x81, mask])
        uudt = uudt_id(self.addr)
        frames = self.link.request_frames(self.addr, req, [uudt], max(self.timeout, 2.0))
        codes_frames = []
        for can_id, f in frames:
            if can_id == uudt:
                codes_frames.append(f)
            elif can_id == self.addr.rx and len(f) >= 4 and f[1] == 0x7F and f[3] != 0x78:
                raise NegativeResponse(f[2], f[3], NRC.get(f[3], ""))
        if not codes_frames:
            raise NoResponse(f"{self.addr}: no GMLAN code answer on {uudt:03X}")
        return parse_a9(codes_frames)

    # Changes the vehicle: passes only inside an approved plan (safety.py).
    def clear_dtcs(self) -> bytes:
        return self.send(bytes([0x04]))
