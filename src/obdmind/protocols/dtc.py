"""Diagnostic trouble codes: SAE J2012 formatting and parsing of OBD-II, UDS and KWP2000 answers."""

from __future__ import annotations

import dataclasses
from typing import Dict, List, Optional

# ISO 14229-1 DTC status bits (UDS 0x19). KWP2000 manufacturers reuse similar bits, not always.
UDS_STATUS_BITS = {
    0: "testFailed",
    1: "testFailedThisOperationCycle",
    2: "pendingDTC",
    3: "confirmedDTC",
    4: "testNotCompletedSinceLastClear",
    5: "testFailedSinceLastClear",
    6: "testNotCompletedThisOperationCycle",
    7: "warningIndicatorRequested",
}


@dataclasses.dataclass
class Dtc:
    code: str                    # SAE form, e.g. P0420 or P0420-1B for UDS (with failure type)
    raw: str                     # hex as the module sent it, e.g. 042017 / 5DF0
    source: str                  # "obd mode 03", "uds 19 02", "kwp 18"
    status: Optional[int] = None
    flags: List[str] = dataclasses.field(default_factory=list)
    description: str = ""
    module: str = ""
    description_source: str = ""  # generic table, <make> table, your private data, your notes
    category: str = ""            # what the code's form says (obdmind.codes.explain)
    failure_type: str = ""        # the failure type byte in words (UDS, GMLAN)
    state: str = ""               # the status byte in words

    def to_dict(self) -> Dict[str, object]:
        return dataclasses.asdict(self)


def sae(hi: int, lo: int) -> str:
    """Two bytes -> SAE J2012 code: 0x0420 -> P0420, 0x5DF0 -> C1DF0."""
    letter = "PCBU"[(hi >> 6) & 0x03]
    return f"{letter}{(hi >> 4) & 0x03}{hi & 0x0F:X}{lo >> 4:X}{lo & 0x0F:X}"


def status_flags(status: int) -> List[str]:
    return [UDS_STATUS_BITS[b] for b in range(8) if status & (1 << b)]


def parse_obd_mode(mode: int, pdu: bytes) -> Optional[List[Dtc]]:
    """OBD-II mode 03 / 07 / 0A answer on CAN: [mode+0x40][count][hi lo]*count."""
    if len(pdu) < 2 or pdu[0] != mode + 0x40:
        return None
    body = pdu[2:]
    out = []
    for i in range(0, len(body) - 1, 2):
        hi, lo = body[i], body[i + 1]
        if hi or lo:
            out.append(Dtc(sae(hi, lo), f"{hi:02X}{lo:02X}", f"obd mode {mode:02X}"))
    return out


def parse_uds_19_02(pdu: bytes) -> Optional[List[Dtc]]:
    """UDS ReadDTCInformation reportDTCByStatusMask answer:
    [59][02][availability mask]([hi][mid][low][status])*"""
    if len(pdu) < 3 or pdu[0] != 0x59 or pdu[1] != 0x02:
        return None
    body = pdu[3:]
    out = []
    for i in range(0, len(body) - 3, 4):
        b0, b1, b2, st = body[i:i + 4]
        out.append(Dtc(f"{sae(b0, b1)}-{b2:02X}", f"{b0:02X}{b1:02X}{b2:02X}", "uds 19 02",
                       st, status_flags(st)))
    return out


def parse_kwp_18(pdu: bytes) -> Optional[List[Dtc]]:
    """KWP2000 ReadDTCByStatus answer, as BMW and others send it:
    [58][count]([hi][lo][status])*count, or without the count byte."""
    if not pdu or pdu[0] != 0x58:
        return None
    if len(pdu) == 1 or (len(pdu) == 2 and pdu[1] == 0):
        return []
    if (len(pdu) - 2) == pdu[1] * 3:
        body = pdu[2:]
    elif (len(pdu) - 1) % 3 == 0:
        body = pdu[1:]
    else:
        body = pdu[2:]
    out = []
    for i in range(0, len(body) - 2, 3):
        hi, lo, st = body[i:i + 3]
        if hi or lo or st:
            out.append(Dtc(f"{hi:02X}{lo:02X}", f"{hi:02X}{lo:02X}", "kwp 18", st))
    return out


def describe(dtcs: List[Dtc], table: Dict[str, str]) -> None:
    """Fill in descriptions from a lookup table keyed by raw hex or SAE code."""
    for d in dtcs:
        d.description = (table.get(d.raw) or table.get(d.raw[:4]) or table.get(d.code)
                         or table.get(d.code.split("-")[0]) or d.description)
