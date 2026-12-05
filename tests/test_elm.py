"""ElmLink against a fake OBDLink MX (ELM327 / STN command set, headers on, spaces on)."""

import pytest

from obdmind.errors import BusError, LinkError, NoResponse
from obdmind.links.base import Address
from obdmind.links.elm import ElmLink
from obdmind.protocols.obd2 import Obd2
from obdmind.protocols.uds import Uds


class FakeMx:
    """Answers like an STN1155 in ATH1 ATS1 mode. Keeps the header settings it was given."""

    def __init__(self):
        self.out = b""
        self.sh, self.cea, self.cp, self.sp, self.sent = "7DF", "", "", "6", []
        self.found = "6"                               # the protocol an automatic search finds

    def reset_input_buffer(self):
        pass

    def close(self):
        pass

    def read(self, n):
        chunk, self.out = self.out[:n], self.out[n:]
        return chunk

    def write(self, data):
        cmd = data.decode().strip().upper()
        self.sent.append(cmd)
        self.out += (self.reply(cmd) + "\r\r>").encode()

    def reply(self, cmd):
        if cmd == "ATZ":
            return "ATZ\r\rELM327 v1.4b"
        if cmd == "ATI":
            return "ELM327 v1.4b"
        if cmd == "STI":
            return "STN1155 v4.0.2"
        if cmd == "STDI":                              # as the OBDLink MX used in development answers
            return "OBDLink MX BT r2.2"
        if cmd == "ATRV":
            return "12.2V"
        if cmd == "ATD":                               # defaults: no custom header or address
            self.sh, self.cea, self.cp = "7DF", "", ""
            return "OK"
        if cmd == "ATDPN":
            return "A" + self.found if self.sp.startswith("A") else self.sp
        if cmd.startswith("ATSH"):
            self.sh = cmd[4:]
            return "OK"
        if cmd.startswith("ATCEA"):
            self.cea = cmd[5:]
            return "OK"
        if cmd.startswith("ATSP"):
            self.sp = cmd[4:]
            return "OK"
        if cmd.startswith("ATCP"):
            self.cp = cmd[4:]
            return "OK"
        if cmd.startswith("AT"):
            return "OK"
        target = (self.sh, self.cea)
        if target == ("7DF", "") and cmd == "0100":
            return "7E8 06 41 00 BE 3E B8 11 00\r7E9 06 41 00 80 00 00 00 00"
        if target == ("7DF", "") and cmd == "0902":
            return ("7E8 10 14 49 02 01 31 4F 42\r7E8 21 44 4D 49 4E 44 44 45\r"
                    "7E8 22 4D 4F 30 30 30 30 31")
        if target == ("6F1", "12") and cmd == "22F190":
            return ("612 F1 10 14 62 F1 90 57 42\r612 F1 21 31 30 4A 30 30 30\r"
                    "612 F1 22 30 52 5A 30 30 30\r612 F1 23 30 30 31 FF FF FF")
        if target == ("6F1", "12") and cmd == "22E12D":
            return "612 F1 03 7F 22 78\r612 F1 05 62 E1 2D 1F 40"
        if target == ("6F1", "29") and cmd == "1802FFFF":
            return "629 F1 08 58 02 5D F0 24 5E 20 60"
        if self.sp == "7" and (self.cp, self.sh) == ("18", "DA30F1") and cmd == "19022D":
            return "18 DA F1 30 07 59 02 FF 04 20 17 09"
        if self.sh == "750" and self.cea == "0F" and cmd == "3E00":
            return "758 0F 02 7E 00"
        if cmd == "BAD":
            return "?"
        if target == ("6F1", "30"):
            return "CAN ERROR"
        return "NO DATA"


@pytest.fixture
def mx():
    fake = FakeMx()
    return ElmLink(fake), fake


def test_init_and_device(mx):
    link, fake = mx
    assert link.device == "STN1155 v4.0.2"
    assert link.adapter == {"elm": "ELM327 v1.4b", "firmware": "STN1155 v4.0.2", "hardware": "OBDLink MX BT r2.2"}
    assert {"ATE0", "ATS1", "ATH1", "ATSP6", "ATCAF1"} <= set(fake.sent)


def test_adapter_without_st_commands_is_named_by_its_elm_version():
    class PlainElm(FakeMx):
        def reply(self, cmd):
            return "?" if cmd.startswith("ST") else super().reply(cmd)

    link = ElmLink(PlainElm())
    assert link.adapter == {"elm": "ELM327 v1.4b"} and link.device == "ELM327 v1.4b"


def test_functional_obd(mx):
    link, _ = mx
    answers = link.request_all(Address.obd(), bytes([0x01, 0x00]))
    assert set(answers) == {"can:7E8", "can:7E9"}
    assert Obd2(link).vin() == "1OBDMINDDEMO00001"


def test_bmw_extended_addressing_multiframe_and_pending(mx):
    link, fake = mx
    uds = Uds(link, Address.bmw(0x12))
    assert uds.read_did(0xF190) == b"WB10J0000RZ000001"
    assert "ATCEA12" in fake.sent and "ATCRA612" in fake.sent and "ATFCSD12300000" in fake.sent
    assert uds.read_did(0xE12D) == bytes([0x1F, 0x40])  # 7F 22 78 waited out


def test_kwp_codes_and_errors(mx):
    link, _ = mx
    ans = link.request(Address.bmw(0x29), bytes.fromhex("1802FFFF"))
    assert ans[0] == 0x58
    with pytest.raises(NoResponse):
        link.request(Address.bmw(0x13), bytes([0x3E, 0x00]))
    with pytest.raises(LinkError):
        link.request(Address.bmw(0x30), bytes([0x3E, 0x00]))
    with pytest.raises(LinkError):  # 7 bytes do not fit one frame with extended addressing
        link.request(Address.bmw(0x12), bytes.fromhex("2EE12C010607EB"))


def test_settings_sent_only_when_changed(mx):
    link, fake = mx
    link.request(Address.bmw(0x12), bytes.fromhex("22F190"))
    n = len(fake.sent)
    link.request(Address.bmw(0x12), bytes.fromhex("22F190"))
    assert len(fake.sent) == n + 1  # only the request itself


def test_29bit_and_sub_address(mx):
    link, fake = mx
    codes = Uds(link, Address.parse("can:18DA30F1")).read_dtcs()
    assert codes[0].code == "P0420-17"
    assert {"ATSP7", "ATCP18", "ATSHDA30F1", "ATCRA18DAF130", "ATFCSH18DA30F1"} <= set(fake.sent)
    assert link.request(Address.parse("can:750.0F"), bytes([0x3E, 0x00])) == bytes([0x7E, 0x00])
    assert "ATSP6" in fake.sent[fake.sent.index("ATSP7"):] and "ATFCSD0F300000" in fake.sent


class OldMx(FakeMx):
    """Like the user's OBDLink MX: reports ELM327 v1.3a, rejects ATCEA. BMW answers are the real
    frames the 2015 Z4's DME sent (raw mode: target byte and ISO-TP header in the data)."""

    def __init__(self):
        super().__init__()
        self.caf, self.cra, self.waiting_fc = "1", "", False

    def reply(self, cmd):
        if cmd.startswith("ATCEA"):
            return "?"
        if cmd.startswith("ATCAF"):
            self.caf = cmd[5:]
            return "OK"
        if cmd.startswith("ATCRA"):
            self.cra = cmd[5:]
            return "OK"
        if cmd.startswith("AT"):
            return super().reply(cmd)
        if self.caf == "0" and self.sh == "6F1" and self.cra == "612":
            if cmd == "12021A8000000000":
                self.waiting_fc = True
                return "612 F1 10 3C 5A 80 00 00 08"
            if cmd == "1230000500000000" and self.waiting_fc:
                self.waiting_fc = False
                return "\r".join([
                    "612 F1 21 66 14 67 01 12 00", "612 F1 22 01 5A 4A 20 15 01", "612 F1 23 05 08 00 00 00 FF",
                    "612 F1 24 FF FF 00 00 00 FF", "612 F1 25 FF FF 00 00 07 62", "612 F1 26 70 41 70 58 93 03",
                    "612 F1 27 30 30 38 39 39 56", "612 F1 28 30 30 30 38 39 39", "612 F1 29 56 30 39 45 49 30",
                    "612 F1 2A 42 FF FF FF FF FF"])
            if cmd == "120418 02 FF FF 00 00".replace(" ", ""):
                return "612 F1 05 58 01 34 29 20 FF"
        return super().reply(cmd)


def test_bmw_addressing_without_atcea_like_the_users_mx():
    fake = OldMx()
    link = ElmLink(fake)
    assert link.state.get("no_cea")
    ident = link.request(Address.parse("bmw:12"), bytes.fromhex("1A 80"))
    assert len(ident) == 0x3C and ident[:2] == bytes.fromhex("5A 80") and ident.endswith(b"V09EI0B")
    assert link.request(Address.parse("bmw:12"), bytes.fromhex("18 02 FF FF")) == bytes.fromhex("58 01 34 29 20")
    assert not any(c.startswith("ATCEA1") for c in fake.sent)      # never asked the adapter for it
    # an OBD request afterwards switches automatic formatting back on
    Obd2(link).vin()
    assert fake.caf == "1"


class Fake29Mx(FakeMx):
    """A vehicle whose OBD-II answers only on 29-bit identifiers (GM heavy-duty trucks)."""

    def reply(self, cmd):
        if not cmd.startswith("AT") and cmd[:2] in ("01", "09"):
            if self.sp.startswith("A") and cmd == "0100":     # automatic search finds protocol 7
                self.found = "7"
                return "SEARCHING...\r18 DA F1 11 06 41 00 98 59 00 13"
            if self.sp == "7" and (self.cp, self.sh) == ("18", "DB33F1") and cmd == "0100":
                return "18 DA F1 11 06 41 00 98 59 00 13"
            return "NO DATA"
        return super().reply(cmd)


def test_generic_obd_falls_back_to_29_bit_and_stays_there():
    fake = Fake29Mx()
    link = ElmLink(fake)
    assert link.request_all(Address.obd(), bytes([0x01, 0x00])) == {"can:18DAF111": bytes.fromhex("41 00 98 59 00 13")}
    assert link.obd_can_ids == "29"
    fake.sent.clear()
    link.request_all(Address.obd(), bytes([0x01, 0x00]))
    assert "ATSH7DF" not in fake.sent           # no second 11-bit try once 29-bit has answered


class FakeVpwMx(FakeMx):
    """A 2003 GM truck on SAE J1850 VPW: 3 header bytes, data, checksum on each line."""

    def reply(self, cmd):
        if cmd.startswith("AT"):
            return super().reply(cmd)
        if self.sp.startswith("A"):
            if cmd != "0100":
                return "NO DATA"
            self.found = "2"
            return "SEARCHING...\r48 6B 10 41 00 BE 1F B8 10 AA"
        if self.sp != "2":
            return "NO DATA"
        return {
            "0101": "48 6B 10 41 01 82 07 65 04 9D",
            "03": "48 6B 10 43 01 33 01 71 00 00 F2",
            "07": "48 6B 10 47 00 00 00 00 00 00 11",
            "0902": ("48 6B 10 49 02 01 00 00 00 31 0A\r48 6B 10 49 02 02 47 43 45 4B 0B\r"
                     "48 6B 10 49 02 03 31 39 54 30 0C\r48 6B 10 49 02 04 33 45 31 30 0D\r"
                     "48 6B 10 49 02 05 30 30 30 30 0E"),
        }.get(cmd, "NO DATA")


def test_older_bus_found_by_the_adapter_generic_obd_only():
    fake = FakeVpwMx()
    link = ElmLink(fake)
    obd = Obd2(link)
    assert link.request_all(Address.obd(), bytes([0x01, 0x00])) == {"ecu:10": bytes.fromhex("41 00 BE 1F B8 10")}
    assert "ATSPA6" in fake.sent and "ATSP2" in fake.sent
    assert link.bus == {"protocol": "2", "name": "SAE J1850 VPW (10.4 kbaud)", "can500": False}
    assert obd.vin() == "1GCEK19T03E100000"
    assert obd.mil_status() == {"ecu:10": {"mil_on": True, "dtc_count": 2}}
    assert [d.code for d in obd.read_dtcs()] == ["P0133", "P0171"]
    with pytest.raises(LinkError, match="only generic OBD-II"):
        link.request(Address.can(0x7E0), bytes([0x3E, 0x00]))      # no module search on this bus


def test_can_500_found_first_and_bus_errors_stop():
    fake = FakeMx()
    link = ElmLink(fake)
    link.request_all(Address.obd(), bytes([0x01, 0x00]))
    assert link.bus["can500"] and link.bus["protocol"] == "6" and "SEARCHING..." not in fake.out.decode()
    with pytest.raises(BusError):
        link.request(Address.bmw(0x30), bytes([0x3E, 0x00]))       # the fake answers CAN ERROR


def test_no_answer_anywhere_leaves_the_bus_unknown():
    class Silent(FakeMx):
        def reply(self, cmd):
            if cmd.startswith("AT"):
                return super().reply(cmd)
            return "SEARCHING...\rUNABLE TO CONNECT" if self.sp.startswith("A") else "NO DATA"

    fake = Silent()
    link = ElmLink(fake)
    with pytest.raises(NoResponse):
        link.request_all(Address.obd(), bytes([0x01, 0x00]))
    assert link.bus is None and fake.sp == "6"                     # back on the fixed default


class FakeFloodMx(FakeMx):
    """OBDLink MX quirk (2018 Corvette, 2026-12-05): after a raw-frame read (ATCF / ATCM), a
    plain ATCRA leaves no receive filter, and a functional request drowns in bus traffic until
    the buffer fills. ATAR brings back automatic filtering."""

    open_filter = False

    def reply(self, cmd):
        if cmd.startswith("ATCF"):
            self.open_filter = True
        if cmd == "ATAR":
            self.open_filter = False
            return "OK"
        if cmd == "0101":
            if self.open_filter:
                return "0F1 28 00 00 41 FF FD\r2C3 06 20 06 A0 00 00 C7 10\r1ED 01 A9 00 00 00 00 14 1A\rBUFFER FULL"
            return "7E8 06 41 01 00 07 E5 00"
        return super().reply(cmd)


def test_raw_frame_read_restores_automatic_filtering():
    fake = FakeFloodMx()
    link = ElmLink(fake)
    obd = Address.obd()
    assert link.request_all(obd, bytes([0x01, 0x01])) == {"can:7E8": bytes.fromhex("41 01 00 07 E5 00")}
    with pytest.raises(LinkError):                    # the GM module answers nothing here; fine
        link.request_frames(Address.can(0x7E0), bytes([0xA9, 0x81, 0x12]), [0x5E8], 1.0)
    assert fake.sent.index("ATAR") > fake.sent.index("ATCF5E8")
    assert link.request_all(obd, bytes([0x01, 0x01])) == {"can:7E8": bytes.fromhex("41 01 00 07 E5 00")}


def test_never_sends_an_empty_line():
    """On an ELM327 an empty line repeats the last command, which could be a clear from a plan:
    interrupting and closing use a space, and command('') is refused."""
    fake = FakeFloodMx()
    raw = []
    write = fake.write
    fake.write = lambda data: raw.append(bytes(data)) or write(data)
    link = ElmLink(fake)
    with pytest.raises(LinkError):
        link.request_frames(Address.can(0x7E0), bytes([0xA9, 0x81, 0x12]), [0x5E8], 1.0)
    link._interrupt()
    link.close()
    with pytest.raises(LinkError, match="empty command"):
        link.command("  ")
    assert raw and not any(d.strip(b" ") in (b"\r", b"") for d in raw if d != b" ")
    assert b" " in raw and b"\r" not in raw


def test_battery_voltage_from_the_adapter(mx):
    link, fake = mx
    assert link.battery_voltage() == 12.2 and "ATRV" in fake.sent

    class NoVolt(FakeMx):
        def reply(self, cmd):
            return "?" if cmd == "ATRV" else super().reply(cmd)

    assert ElmLink(NoVolt()).battery_voltage() is None
