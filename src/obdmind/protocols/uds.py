"""UDS (ISO 14229) and KWP2000 (ISO 14230) requests over any link."""

from __future__ import annotations

from typing import List

from ..errors import NegativeResponse
from ..links.base import Address, Link
from . import dtc as dtcmod

NRC = {
    0x10: "generalReject", 0x11: "serviceNotSupported", 0x12: "subFunctionNotSupported",
    0x13: "incorrectMessageLengthOrInvalidFormat", 0x14: "responseTooLong", 0x21: "busyRepeatRequest",
    0x22: "conditionsNotCorrect", 0x24: "requestSequenceError", 0x31: "requestOutOfRange",
    0x33: "securityAccessDenied", 0x35: "invalidKey", 0x36: "exceededNumberOfAttempts",
    0x37: "requiredTimeDelayNotExpired", 0x72: "generalProgrammingFailure",
    0x78: "requestCorrectlyReceivedResponsePending", 0x7E: "subFunctionNotSupportedInActiveSession",
    0x7F: "serviceNotSupportedInActiveSession",
}


# UDS status bits that mean a real fault: testFailed 01, pendingDTC 04, confirmedDTC 08,
# testFailedSinceLastClear 20. Left out: 02 (failed this cycle, always with 01), 10 / 40 (test not
# completed), 80 (warning lamp: only together with a failure).
FAULT_MASK = 0x2D


def check(req: bytes, ans: bytes) -> bytes:
    """Return ans if it is the positive answer to req, raise NegativeResponse otherwise."""
    if len(ans) >= 3 and ans[0] == 0x7F:
        raise NegativeResponse(ans[1], ans[2], NRC.get(ans[2], ""))
    if not ans or ans[0] != (req[0] + 0x40) & 0xFF:
        raise NegativeResponse(req[0], 0x00, f"unexpected answer {ans.hex(' ').upper()}")
    return ans


class Uds:
    """UDS client for one module."""

    def __init__(self, link: Link, addr: Address, timeout: float = 1.0) -> None:
        self.link, self.addr, self.timeout = link, addr, timeout

    def send(self, req: bytes, timeout: float | None = None) -> bytes:
        return check(req, self.link.request(self.addr, req, timeout or self.timeout))

    def tester_present(self, timeout: float | None = None) -> bytes:
        return self.send(bytes([0x3E, 0x00]), timeout)

    def read_did(self, did: int) -> bytes:
        req = bytes([0x22, did >> 8, did & 0xFF])
        ans = self.send(req)
        if ans[1:3] != req[1:3]:
            raise NegativeResponse(0x22, 0x00, f"answer for DID {ans[1:3].hex()} instead of {did:04X}")
        return ans[3:]

    def read_dtcs(self, status_mask: int = FAULT_MASK) -> List[dtcmod.Dtc]:
        """Codes that have actually failed. Asking with mask FF makes many modules (VW group) list
        every code they monitor, with only 'test not completed' bits set: hundreds of non-faults,
        sometimes too many to send. Modules that ignore the mask are filtered here."""
        ans = self.send(bytes([0x19, 0x02, status_mask]), timeout=max(self.timeout, 2.0))
        codes = dtcmod.parse_uds_19_02(ans) or []
        return [d for d in codes if d.status is None or d.status & status_mask]

    # Requests below change the vehicle. They only pass when the link is a GuardedLink running an
    # approved plan (safety.py); calling them directly raises NotAllowed there.
    def clear_dtcs(self, group: int = 0xFFFFFF) -> bytes:
        return self.send(bytes([0x14, group >> 16 & 0xFF, group >> 8 & 0xFF, group & 0xFF]), timeout=5.0)

    def write_did(self, did: int, value: bytes) -> bytes:
        return self.send(bytes([0x2E, did >> 8, did & 0xFF]) + value, timeout=3.0)


class Kwp:
    """KWP2000 client for one module (older BMW modules, many 2000s vehicles)."""

    def __init__(self, link: Link, addr: Address, timeout: float = 1.0) -> None:
        self.link, self.addr, self.timeout = link, addr, timeout

    def send(self, req: bytes, timeout: float | None = None) -> bytes:
        return check(req, self.link.request(self.addr, req, timeout or self.timeout))

    def read_ident(self) -> bytes:
        return self.send(bytes([0x1A, 0x80]))[2:]

    def read_local_id(self, lid: int) -> bytes:
        return self.send(bytes([0x21, lid]))[2:]

    # ReadDTCByStatus forms in the order tried: the common one, then BMW's (18 02 FF FF answered on
    # most E89 Z4 modules; the gateway wanted 18 00 FF 00).
    DTC_REQUESTS = ("18 02 FF 00", "18 02 FF FF", "18 00 FF 00")

    def read_dtcs(self) -> List[dtcmod.Dtc]:
        last: NegativeResponse | None = None
        for req in self.DTC_REQUESTS:
            try:
                ans = self.send(bytes.fromhex(req.replace(" ", "")), timeout=max(self.timeout, 2.0))
            except NegativeResponse as exc:
                if exc.nrc not in (0x12, 0x31, 0x13):   # format / range: try the next form
                    raise
                last = exc
                continue
            return dtcmod.parse_kwp_18(ans) or []
        assert last is not None
        raise last

    def clear_dtcs(self) -> bytes:
        return self.send(bytes([0x14, 0xFF, 0x00]), timeout=5.0)
