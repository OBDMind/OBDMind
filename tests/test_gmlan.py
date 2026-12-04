"""GMLAN (GM Global A): code parsing, the MX raw-frame request, clearing as a plan."""

from obdmind import features, profiles
from obdmind.links import open_link
from obdmind.links.base import Address
from obdmind.links.elm import ElmLink
from obdmind.protocols import gmlan
from obdmind.safety import GuardedLink, is_read_only

from test_elm import FakeMx


def test_parse_a9_frames_from_the_c7():
    codes = gmlan.parse_a9([bytes.fromhex("81 B1 09 00 19 00 00 00"), bytes.fromhex("81 00 00 00 FF 00 00 00"),
                            bytes.fromhex("81 C1 00 00 08 00 00 00")])   # after the end marker: ignored
    assert [(d.code, d.raw, d.status) for d in codes] == [("B3109-00", "B10900", 0x19)]
    assert gmlan.part_number(bytes.fromhex("00 C1 66 81")) == "12674689"
    assert gmlan.uudt_id(Address.can(0x241, 0x641)) == 0x541 and gmlan.uudt_id(Address.can(0x7E0)) == 0x5E8
    assert is_read_only(bytes([0xA9, 0x81, 0x12])) and not is_read_only(bytes([0x04]))


class GmMx(FakeMx):
    """Adds what the real C7 + MX did: ATCF/ATCM filter, ATCAF0, raw A9 answers on 0x541."""

    def __init__(self):
        super().__init__()
        self.caf, self.cf, self.cm = "ATCAF1", "", ""

    def reply(self, cmd):
        if cmd.startswith("ATCAF"):
            self.caf = cmd
            return "OK"
        if cmd.startswith("ATCF"):
            self.cf = cmd
            return "OK"
        if cmd.startswith("ATCM"):
            self.cm = cmd
            return "OK"
        if self.sh == "241" and cmd == "03A98112":
            assert (self.caf, self.cf, self.cm) == ("ATCAF0", "ATCF441", "ATCM4FF")
            return ("642 03 7F A9 78 AA AA AA AA\r541 81 B1 09 00 19 00 00 00\r"
                    "541 81 00 00 00 FF 00 00 00\r1EB 00 00")
        return super().reply(cmd)


def test_mx_reads_gmlan_codes():
    fake = GmMx()
    mx = ElmLink(fake)
    codes, used = features.read_module_dtcs(mx, Address.parse("can:241/641"), "gmlan")
    assert used == "gmlan" and [d.code for d in codes] == ["B3109-00"]
    assert fake.caf == "ATCAF1"            # automatic formatting back on afterwards


def test_auto_falls_back_to_gmlan_and_clear_plan():
    sim = GuardedLink(open_link("sim:gmc-demo"))
    codes, used = features.read_module_dtcs(sim, Address.parse("can:241/641"), "auto")
    assert used == "gmlan" and codes[0].code == "B3109-00"
    c7 = profiles.get("chevrolet-corvette-c7")
    plan = features.plan_clear_dtcs(c7, ["body-control"], generic=False)
    assert [(s.addr, s.request) for s in plan.steps] == [("can:241/641", "04")]
    assert plan.verified                  # 04 -> 44 confirmed on the C7 body control module


def test_c7_profile_matches_only_c7_vins():
    ids = lambda vin: [p.id for p in profiles.for_vin(vin)]
    assert "chevrolet-corvette-c7" in ids("1G1YB3D70J5000000")       # 2018
    assert "chevrolet-corvette-c7" not in ids("1G1YA2D41L5000000")   # 2020 (C8, Global B)
    assert "chevrolet-corvette-c7" not in ids("1G1ZD5ST0JF000000")   # other Chevrolet
