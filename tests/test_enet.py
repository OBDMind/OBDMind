"""HSFZ and DoIP links against a fake BMW gateway on localhost."""

import socket
import struct
import threading

import pytest

from obdmind.errors import NoResponse
from obdmind.links.base import Address
from obdmind.links.enet import DoipLink, HsfzLink, parse_doip_ident, parse_hsfz_ident
from obdmind.protocols.uds import Uds

ECU = 0x12
VIN = b"WB10J0000RZ000001"
ANSWERS = {
    bytes([0x22, 0xF1, 0x90]): bytes([0x62, 0xF1, 0x90]) + VIN,
    bytes([0x22, 0xE1, 0x2D]): bytes([0x62, 0xE1, 0x2D, 0x1F, 0x40]),
}


def answer(req):
    return ANSWERS.get(req, bytes([0x7F, req[0], 0x31]))


class FakeGateway(threading.Thread):
    def __init__(self, proto):
        super().__init__(daemon=True)
        self.proto = proto
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]

    @staticmethod
    def recv_exact(c, n):
        b = b""
        while len(b) < n:
            chunk = c.recv(n - len(b))
            if not chunk:
                raise ConnectionError
            b += chunk
        return b

    def run(self):
        c, _ = self.srv.accept()
        try:
            while True:
                if self.proto == "hsfz":
                    length, _ = struct.unpack(">IH", self.recv_exact(c, 6))
                    p = self.recv_exact(c, length)
                    c.sendall(struct.pack(">IH", length, 0x0002) + p)          # ack echo
                    src, dst, req = p[0], p[1], p[2:]
                    if dst == 0x00:                                            # as a BMW R 1250 GS
                        c.sendall(struct.pack(">IH", 2, 0x0043) + bytes([src, dst]))  # does: no such target
                        continue
                    if dst != ECU:
                        continue
                    if req == bytes([0x22, 0xE1, 0x2D]):                       # alive check + pending
                        c.sendall(struct.pack(">IH", 0, 0x0012))
                        c.sendall(struct.pack(">IH", 5, 1) + bytes([ECU, src, 0x7F, 0x22, 0x78]))
                    r = answer(req)
                    c.sendall(struct.pack(">IH", 2 + len(r), 0x0001) + bytes([ECU, src]) + r)
                else:
                    _, _, ptype, length = struct.unpack(">BBHI", self.recv_exact(c, 8))
                    p = self.recv_exact(c, length)
                    if ptype == 0x0005:
                        r = struct.pack(">HH", 0x0EF3, 0x0010) + bytes([0x10]) + bytes(4)
                        c.sendall(struct.pack(">BBHI", 3, 0xFC, 0x0006, len(r)) + r)
                        continue
                    src, dst = struct.unpack(">HH", p[:4])
                    c.sendall(struct.pack(">BBHI", 3, 0xFC, 0x8002, 5) + p[2:4] + p[0:2] + b"\x00")
                    if dst == ECU:
                        r = struct.pack(">HH", ECU, src) + answer(p[4:])
                        c.sendall(struct.pack(">BBHI", 3, 0xFC, 0x8001, len(r)) + r)
        except (ConnectionError, OSError):
            pass
        finally:
            c.close()


@pytest.mark.parametrize("proto", ["hsfz", "doip"])
def test_enet_link(proto):
    gw = FakeGateway(proto)
    gw.start()
    link = (HsfzLink if proto == "hsfz" else DoipLink)("127.0.0.1", gw.port)
    try:
        uds = Uds(link, Address.bmw(ECU))
        assert uds.read_did(0xF190) == VIN
        assert uds.read_did(0xE12D) == bytes([0x1F, 0x40])
        with pytest.raises(NoResponse):
            link.request(Address.bmw(0x13), bytes([0x3E, 0x00]), timeout=0.3)
        if proto == "hsfz":
            with pytest.raises(NoResponse, match="no module at this address"):
                link.request(Address.bmw(0x00), bytes([0x3E, 0x00]), timeout=0.3)
    finally:
        link.close()


def test_ident_parsers():
    body = b"DIAGADR10BMWMAC001A37112233BMWVIN" + VIN
    info = parse_hsfz_ident(struct.pack(">IH", len(body), 0x0011) + body)
    assert info["mac"] == "001A37112233" and info["vin"] == VIN.decode() and info["diag_addr"] == "10"
    body = b"DIAGADR60BMWMAC000B5D000000BMWVIN" + VIN                 # BMW Motorrad gateway
    assert parse_hsfz_ident(struct.pack(">IH", len(body), 0x0011) + body)["diag_addr"] == "60"
    p = VIN + struct.pack(">H", 0x0010) + bytes(13)
    info = parse_doip_ident(struct.pack(">BBHI", 3, 0xFC, 0x0004, len(p)) + p)
    assert info["vin"] == VIN.decode() and info["logical_address"] == "0x0010"
