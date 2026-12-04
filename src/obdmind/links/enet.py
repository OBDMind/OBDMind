"""BMW ENET link: an Ethernet cable from the OBD socket (pins 3/11 RX, 12/13 TX, pin 8 activation)
to the PC. Two framings exist:

  HSFZ  TCP 6801 (BMW F/G-series, BMW Motorrad):
        [len u32 BE = 2 + data][control u16][source][target][UDS data]
        control 0x0001 data, 0x0002 ack (echo of the request), 0x0012 alive check (answer 0x0013),
        0x0010 terminal 15, 0x0011 identification. Discovery: UDP 6811, request 00 00 00 00 00 11.
  DoIP  TCP 13400 (ISO 13400-2, BMW G-series and later, protocol version 0x03):
        routing activation 0x0005 / 0x0006, diagnostic message 0x8001, ack 0x8002, nack 0x8003,
        alive check 0x0007 / 0x0008. Discovery: UDP 13400 vehicle identification request 0x0001.

HSFZ framing follows the description in EdiabasLib (EdInterfaceEnet.cs).
"""

from __future__ import annotations

import socket
import struct
import time
from typing import Any, Dict, List, Optional, Tuple

from ..errors import LinkError, NoResponse
from .base import Address, Link

HSFZ_DIAG_PORT = 6801
HSFZ_IDENT_PORT = 6811
DOIP_PORT = 13400
HSFZ_TESTER = 0xF4
DOIP_TESTER = 0x0EF3
DOIP_VER = 0x03
PENDING_WAIT = 5.0


def _pending(uds: bytes, sid: int) -> bool:
    return len(uds) >= 3 and uds[0] == 0x7F and uds[1] == sid and uds[2] == 0x78


# ---------------------------------------------------------------------------------------------
# Discovery
# ---------------------------------------------------------------------------------------------
def local_ipv4s() -> List[str]:
    ips = set()
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ips.add(info[4][0])
    except OSError:
        pass
    return sorted(ip for ip in ips if not ip.startswith("127."))


def parse_hsfz_ident(data: bytes) -> Optional[Dict[str, str]]:
    """HSFZ identification answer: 'DIAGADR' + 2 characters at offset 6 (10 on BMW cars, 60 seen on
    a BMW Motorrad R 1250 GS), 'BMWMAC' + 12 at 15, 'BMWVIN' + 17 at 33."""
    if len(data) < 6 + 38 or data[6:13] != b"DIAGADR" or data[15:21] != b"BMWMAC":
        return None
    out = {"proto": "hsfz", "diag_addr": data[13:15].decode("ascii", "replace"),
           "mac": data[21:33].decode("ascii", "replace")}
    if len(data) >= 39 + 17:
        out["vin"] = data[39:56].decode("ascii", "replace")
    return out


def parse_doip_ident(data: bytes) -> Optional[Dict[str, str]]:
    """DoIP vehicle announcement 0x0004: VIN(17) logical address(2) EID(6) GID(6) ..."""
    if len(data) < 8 + 32 or data[0] != DOIP_VER or data[2:4] != b"\x00\x04":
        return None
    p = data[8:]
    return {
        "proto": "doip",
        "vin": p[0:17].decode("ascii", "replace"),
        "logical_address": f"0x{(p[17] << 8) | p[18]:04X}",
        "eid": p[19:25].hex(":"),
    }


def discover(timeout: float = 2.0) -> List[Dict[str, str]]:
    """Broadcast HSFZ and DoIP identification requests on every local interface."""
    hsfz_req = bytes([0, 0, 0, 0, 0, 0x11])
    doip_req = bytes([DOIP_VER, ~DOIP_VER & 0xFF, 0x00, 0x01, 0, 0, 0, 0])
    found: Dict[Tuple[str, str], Dict[str, str]] = {}
    socks = []
    for ip in local_ipv4s() or ["0.0.0.0"]:
        try:
            s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
            s.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
            s.bind((ip, 0))
            s.settimeout(0.2)
        except OSError:
            continue
        targets = ["255.255.255.255"] + (["169.254.255.255"] if ip.startswith("169.254.") else [])
        for t in targets:
            for port, req in ((HSFZ_IDENT_PORT, hsfz_req), (DOIP_PORT, doip_req)):
                try:
                    s.sendto(req, (t, port))
                except OSError:
                    pass
        socks.append((ip, s))
    end = time.monotonic() + timeout
    while time.monotonic() < end and socks:
        for local_ip, s in socks:
            try:
                data, (rip, rport) = s.recvfrom(1500)
            except (socket.timeout, OSError):
                continue
            info = parse_hsfz_ident(data) if rport == HSFZ_IDENT_PORT else parse_doip_ident(data)
            if info:
                info.update({"ip": rip, "local_ip": local_ip})
                found[(rip, info["proto"])] = info
    for _, s in socks:
        s.close()
    return list(found.values())


# ---------------------------------------------------------------------------------------------
# Links
# ---------------------------------------------------------------------------------------------
class _TcpLink(Link):
    schemes = frozenset({"bmw"})

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        kind = "DoIP" if self.name == "doip" else "HSFZ"
        return {"protocol": self.name, "name": f"Ethernet (BMW ENET, {kind})", "can500": True}

    def __init__(self, host: str, port: int, verbose: bool) -> None:
        try:
            self.sock = socket.create_connection((host, port), timeout=3.0)
        except OSError as exc:
            raise LinkError(f"cannot connect to {host}:{port}: {exc}") from exc
        self.sock.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        self.verbose = verbose
        self.host = host
        self.announcement: Dict[str, str] = {}     # the discovery answer, when the link came from it

    @property
    def announced_vin(self) -> Optional[str]:
        vin = self.announcement.get("vin", "").strip()
        return vin if len(vin) == 17 else None

    def _recv_exact(self, n: int, deadline: float) -> bytes:
        buf = b""
        while len(buf) < n:
            left = deadline - time.monotonic()
            if left <= 0:
                raise socket.timeout()
            self.sock.settimeout(left)
            chunk = self.sock.recv(n - len(buf))
            if not chunk:
                raise LinkError("connection closed by the vehicle")
            buf += chunk
        return buf

    def _trace(self, d: str, data: bytes) -> None:
        if self.verbose:
            print(f"    [{self.name} {d}] {data.hex(' ').upper()}")

    def _check(self, addr: Address) -> None:
        if addr.scheme != "bmw":
            raise LinkError(f"ENET reaches BMW logical addresses only, not '{addr}'")

    def close(self) -> None:
        try:
            self.sock.close()
        except OSError:
            pass


class HsfzLink(_TcpLink):
    name = "hsfz"

    def __init__(self, host: str, port: int = HSFZ_DIAG_PORT, verbose: bool = False) -> None:
        super().__init__(host, port, verbose)

    def _send(self, ctrl: int, payload: bytes) -> None:
        msg = struct.pack(">IH", len(payload), ctrl) + payload
        self._trace("TX", msg)
        self.sock.sendall(msg)

    def _recv(self, deadline: float) -> Tuple[int, bytes]:
        hdr = self._recv_exact(6, deadline)
        length, ctrl = struct.unpack(">IH", hdr)
        payload = self._recv_exact(length, deadline) if length else b""
        self._trace("RX", hdr + payload)
        return ctrl, payload

    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        self._check(addr)
        ecu = addr.ecu
        self._send(0x0001, bytes([HSFZ_TESTER, ecu]) + data)
        deadline = time.monotonic() + timeout
        acked = False
        while True:
            try:
                ctrl, p = self._recv(deadline)
            except socket.timeout:
                raise NoResponse(f"{addr}: " + ("no response" if acked else "no ack from gateway"))
            if ctrl == 0x0002:
                acked = True
            elif ctrl == 0x0012:
                self._send(0x0013, bytes([0x00, HSFZ_TESTER]))
            elif ctrl == 0x0001 and len(p) >= 2 and p[0] == ecu and p[1] == HSFZ_TESTER:
                uds = p[2:]
                if _pending(uds, data[0]):
                    deadline = time.monotonic() + PENDING_WAIT
                    continue
                return uds
            elif ctrl == 0x0043:   # destination address not known to the gateway: nobody there
                raise NoResponse(f"{addr}: no module at this address (gateway control word 0x0043)")
            elif ctrl >= 0x0040:
                raise LinkError(f"gateway error control word 0x{ctrl:04X} {p.hex(' ').upper()}")


class DoipLink(_TcpLink):
    name = "doip"

    def __init__(self, host: str, port: int = DOIP_PORT, verbose: bool = False) -> None:
        super().__init__(host, port, verbose)
        self._activate()

    def _send(self, ptype: int, payload: bytes) -> None:
        msg = struct.pack(">BBHI", DOIP_VER, ~DOIP_VER & 0xFF, ptype, len(payload)) + payload
        self._trace("TX", msg)
        self.sock.sendall(msg)

    def _recv(self, deadline: float) -> Tuple[int, bytes]:
        hdr = self._recv_exact(8, deadline)
        _, _, ptype, length = struct.unpack(">BBHI", hdr)
        payload = self._recv_exact(length, deadline) if length else b""
        self._trace("RX", hdr + payload)
        return ptype, payload

    def _activate(self) -> None:
        self._send(0x0005, struct.pack(">HB", DOIP_TESTER, 0x00) + bytes(4))
        deadline = time.monotonic() + 3.0
        while True:
            try:
                ptype, p = self._recv(deadline)
            except socket.timeout:
                raise LinkError("DoIP routing activation: no answer")
            if ptype == 0x0006:
                code = p[4] if len(p) > 4 else -1
                if code != 0x10:
                    raise LinkError(f"DoIP routing activation refused, code 0x{code:02X}")
                return

    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        self._check(addr)
        ecu = addr.ecu
        self._send(0x8001, struct.pack(">HH", DOIP_TESTER, ecu) + data)
        deadline = time.monotonic() + timeout
        while True:
            try:
                ptype, p = self._recv(deadline)
            except socket.timeout:
                raise NoResponse(f"{addr}: no response")
            if ptype == 0x8003:
                raise LinkError(f"DoIP nack code 0x{p[4]:02X}" if len(p) > 4 else "DoIP nack")
            if ptype == 0x0007:
                self._send(0x0008, struct.pack(">H", DOIP_TESTER))
            elif ptype == 0x8001 and len(p) >= 4 and ((p[0] << 8) | p[1]) == ecu:
                uds = p[4:]
                if _pending(uds, data[0]):
                    deadline = time.monotonic() + PENDING_WAIT
                    continue
                return uds


def open_enet(target: str = "auto", verbose: bool = False) -> Link:
    """target: 'auto' (discover), '<ip>', '<ip>:hsfz', '<ip>:doip', or '<ip>:<proto>:<port>'."""
    proto: Optional[str] = None
    port: Optional[int] = None
    announcement: Dict[str, str] = {}
    if target in ("", "auto"):
        found = discover()
        if not found:
            raise LinkError("no BMW ENET vehicle found: check cable, ignition on, Ethernet link up "
                            "(169.254.x.x address), VPN off")
        host, proto = found[0]["ip"], found[0]["proto"]
        announcement = found[0]
    else:
        parts = target.split(":")
        host = parts[0]
        if len(parts) > 1:
            proto = parts[1].lower()
        if len(parts) > 2:
            port = int(parts[2])
    proto = proto or "hsfz"
    link: _TcpLink
    if proto == "hsfz":
        link = HsfzLink(host, port or HSFZ_DIAG_PORT, verbose)
    elif proto == "doip":
        link = DoipLink(host, port or DOIP_PORT, verbose)
    else:
        raise LinkError(f"unknown ENET protocol '{proto}' (hsfz or doip)")
    link.announcement = announcement
    return link


def describe(found: List[Dict[str, Any]]) -> str:
    return "\n".join(f"{v['proto'].upper()} {v['ip']} VIN {v.get('vin', '?')}" for v in found) or "none"
