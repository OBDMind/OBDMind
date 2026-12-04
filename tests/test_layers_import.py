"""Addresses, profile layers (extends), protocol fallback and the opendbc importer."""

import importlib.util
import pathlib
import textwrap

import pytest

from obdmind import profiles
from obdmind.features import read_module_dtcs
from obdmind.links import SimLink
from obdmind.links.base import Address

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_address_forms():
    assert Address.parse("can:750.0F") == Address.can(0x750, ext=0x0F)
    assert Address.can(0x750, ext=0x0F).rx == 0x758
    a = Address.parse("can:18DA10F1")
    assert a.bits29 and a.rx == 0x18DAF110 and a.key() == "can:18DA10F1"
    assert Address.parse("can:700/76A").key() == "can:700/76A"
    for k in ("can:7E0", "can:750.0F", "can:18DA30F1", "can:700/76A.12", "bmw:12", "obd"):
        assert Address.parse(k).key() == k


def test_extends_merges_by_module_name(tmp_path, monkeypatch):
    (tmp_path / "x").mkdir()
    (tmp_path / "x" / "base.yaml").write_text(textwrap.dedent("""
        id: car-base
        name: Car (generated)
        make: x
        modules:
          - {name: abs, address: "can:7B0", protocol: auto}
          - {name: eps, address: "can:7A1", protocol: auto}
        service: {status: [{name: odo, module: abs, did: "1234", type: u16}]}
    """), encoding="utf-8")
    (tmp_path / "x" / "car.yaml").write_text(textwrap.dedent("""
        id: car
        extends: car-base
        name: Car (confirmed)
        verified: true
        modules:
          - {name: abs, protocol: kwp, verified: true}
          - {name: hvac, address: "can:7C4"}
    """), encoding="utf-8")
    monkeypatch.setenv("OBDMIND_PROFILES", str(tmp_path))
    p = profiles.get("car")
    mods = {m.name: m for m in p.modules}
    assert p.name == "Car (confirmed)" and p.verified and p.raw["extends"] == "car-base"
    assert mods["abs"].protocol == "kwp" and mods["abs"].verified and mods["abs"].address.key() == "can:7B0"
    assert mods["eps"].protocol == "auto" and set(mods) == {"abs", "eps", "hvac"}
    assert p.service["status"][0]["did"] == 0x1234


def test_dtc_protocol_fallback():
    sim = SimLink({"can:7B0": {bytes.fromhex("18 02 FF 00"): bytes.fromhex("58 01 C1 23 60")}})
    codes, used = read_module_dtcs(sim, Address.parse("can:7B0"), "auto")
    assert used == "kwp" and codes[0].raw == "C123"


FAKE_VALUES = """
from opendbc.car.fw_query_definitions import FwQueryConfig, Request, StdQueries, p16
from opendbc.car import uds
VERSION_REQ = bytes([uds.SERVICE_TYPE.READ_DATA_BY_IDENTIFIER]) + p16(0xF181)
VERSION_RESP = bytes([uds.SERVICE_TYPE.READ_DATA_BY_IDENTIFIER + 0x40]) + p16(0xF181)
class CAR(Platforms):
  MAKER_ROADSTER = PlatformConfig([MakerCarDocs("Maker Roadster 2020-22"), MakerCarDocs("Maker Roadster Sport 2021")], specs)
  MAKER_VAN = PlatformConfig([MakerCarDocs("Maker Van 2019")], specs)
FW_QUERY_CONFIG = FwQueryConfig(
  requests=[
    Request([StdQueries.TESTER_PRESENT_REQUEST, VERSION_REQ], [StdQueries.TESTER_PRESENT_RESPONSE, VERSION_RESP],
            whitelist_ecus=[Ecu.engine, Ecu.abs]),
    Request([b"\\x1a\\x88\\x01"], [b"\\x5a\\x88\\x01"], whitelist_ecus=[Ecu.abs, Ecu.fwdRadar], bus=0),
    *[Request([VERSION_REQ], [VERSION_RESP], bus=b) for b in (0, 1)],
  ],
  extra_ecus=[(Ecu.hvac, 0x7c4, None)],
)
"""
FAKE_FP = """
FW_VERSIONS = {
  CAR.MAKER_ROADSTER: {
    (Ecu.engine, 0x7e0, None): [b'ENG-001\\x00\\x00', b'ENG-002\\x00\\x00'],
    (Ecu.abs, 0x7b0, None): [b'ABS-1'],
    (Ecu.fwdRadar, 0x750, 0xf): [b'\\x01RAD\\xff'],
  },
  CAR.MAKER_VAN: {
    (Ecu.engine, 0x18da10f1, None): [b'VAN'],
  },
}
"""
FAKE_UDS = """
class SERVICE_TYPE(IntEnum):
  TESTER_PRESENT = 0x3E
  READ_DATA_BY_IDENTIFIER = 0x22
"""
FAKE_FWQ = """
class StdQueries:
  TESTER_PRESENT_REQUEST = bytes([uds.SERVICE_TYPE.TESTER_PRESENT, 0x0])
  TESTER_PRESENT_RESPONSE = bytes([uds.SERVICE_TYPE.TESTER_PRESENT + 0x40, 0x0])
"""


def test_importer_on_fake_opendbc(tmp_path, monkeypatch):
    src = tmp_path / "opendbc-src"
    car = src / "opendbc" / "car"
    (car / "maker").mkdir(parents=True)
    (car / "uds.py").write_text(FAKE_UDS)
    (car / "fw_query_definitions.py").write_text(FAKE_FWQ)
    (car / "maker" / "values.py").write_text(FAKE_VALUES)
    (car / "maker" / "fingerprints.py").write_text(FAKE_FP)
    (src / "LICENSE").write_text("MIT License\n\nCopyright (c) comma.ai")
    out = tmp_path / "profiles"

    spec = importlib.util.spec_from_file_location("import_opendbc", ROOT / "tools" / "import_opendbc.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--source", str(src), "--ref", "abc123", "--makes", "maker", "--out", str(out)]) == 0

    monkeypatch.setenv("OBDMIND_PROFILES", str(out))
    road = profiles.get("maker-roadster-opendbc")
    mods = {m.name: m for m in road.modules}
    assert road.name == "Maker Roadster 2020-22 (+ variants)"
    assert mods["engine"].protocol == "uds" and mods["engine"].raw["fw_versions"] == ["ENG-001", "ENG-002"]
    assert mods["abs"].protocol == "auto"                      # answers both the UDS and the KWP request
    assert mods["fwd-radar"].address.key() == "can:750.0F"
    assert mods["fwd-radar"].protocol == "auto"                # KWP request plus the comprehension's UDS ones
    assert len(road.raw["identify"]) == 4                      # 2 plain + 2 from the *[... for b in (0, 1)]
    assert mods["fwd-radar"].raw["fw_versions"] == ["\x01RAD\xff"]
    assert mods["fwd-radar"].raw["reach"] == ["harness-bus-0", "obd-port"]
    assert mods["hvac-7c4"].address.key() == "can:7C4"        # make-wide extra module
    van = profiles.get("maker-van-opendbc")
    assert van.modules[0].address.bits29
    anym = profiles.get("maker-any-model-opendbc")
    assert len(anym.modules) == 5
    notice = (out / "THIRD_PARTY.md").read_text()
    assert "abc123" in notice and "comma.ai" in notice
    assert (out / "maker" / "opendbc" / "maker-roadster.yaml").read_text().splitlines()[1].startswith("# GENERATED")


def test_uds_codes_without_a_fault_bit_are_dropped():
    # VW style: a module that ignores the mask and lists monitored codes with status 10 / 40
    ans = bytes.fromhex("59 02 FF  02 02 67 08  00 00 74 10  51 00 04 40  01 71 00 2F")
    sim = SimLink({"can:710/77A": {bytes.fromhex("19 02 2D"): ans}})
    codes, used = read_module_dtcs(sim, Address.parse("can:710/77A"), "uds")
    assert [(d.code, d.status) for d in codes] == [("P0202-67", 0x08), ("P0171-00", 0x2F)]


def test_silent_module_is_retried_after_the_obd_quiet_time(monkeypatch):
    from obdmind import features
    from obdmind.errors import NoResponse

    class SleepyEgs(SimLink):
        """Like the Z4's transmission: silent for a while after a generic OBD-II request."""
        calls = 0

        def request(self, addr, data, timeout=1.0):
            if addr.key() == "bmw:18":
                SleepyEgs.calls += 1
                if SleepyEgs.calls == 1:
                    raise NoResponse("bmw:18: no response")
            return super().request(addr, data, timeout)

    sim = SleepyEgs({"bmw:18": {bytes.fromhex("18 02 FF FF"): bytes.fromhex("58 00")},
                     "can:7E0": {bytes([m]): bytes([m + 0x40, 0]) for m in (3, 7, 0x0A)}})
    prof = profiles.Profile.__new__(profiles.Profile)
    egs = profiles.Module("egs", Address.parse("bmw:18"), "kwp", dtc_request="18 02 FF FF")
    monkeypatch.setattr(features, "OBD_QUIET_S", 0.0)
    prof.modules, prof.make = [egs], "bmw"
    r = features.scan_dtcs(sim, prof)
    assert list(r["modules"]) == ["generic OBD-II", "egs"]       # generic still listed first
    assert r["modules"]["egs"] == {"ok": True, "address": "bmw:18", "dtcs": [], "retried": True}
