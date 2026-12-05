"""Generic OBD-II beyond codes: readiness, mode 06 / 05 test results, current data, mode 09."""

from typing import Any, Dict, Optional

from obdmind.api import Session
from obdmind.links.sim import SimLink
from obdmind.protocols import j1979
from obdmind.protocols.obd2 import Obd2, is_can
from obdmind.ui import model
from obdmind.ui.report import render


def h(s: str) -> bytes:
    return bytes.fromhex(s.replace(" ", ""))


def test_readiness_spark_with_drive_cycle():
    r = j1979.readiness(h("82 07 E5 04"), h("00 07 E5 25"))
    assert r["mil_on"] and r["dtc_count"] == 2 and r["ignition"] == "spark"
    mons = {m["name"]: m for m in r["monitors"]}
    assert "A/C refrigerant" not in mons and "secondary air system" not in mons    # not supported
    assert mons["evaporative system"]["since_clear"] == "not complete"
    assert mons["catalyst"] == {"name": "catalyst", "kind": "non-continuous", "since_clear": "complete",
                                "this_cycle": "not complete"}
    assert mons["misfire"]["kind"] == "continuous"


def test_readiness_diesel_and_disabled_this_cycle():
    # diesel (B bit 3); C: NOx/SCR, boost, PM filter, EGR; D: PM filter not complete
    r = j1979.readiness(h("00 0F CA 40"), h("00 07 0A 00"))
    assert r["ignition"] == "compression (diesel)"
    mons = {m["name"]: m for m in r["monitors"]}
    assert set(mons) >= {"NOx / SCR aftertreatment", "boost pressure", "particulate filter", "EGR / VVT system"}
    assert mons["particulate filter"]["since_clear"] == "not complete"
    assert mons["particulate filter"]["this_cycle"] == "disabled"         # not enabled in PID 41 byte C
    assert j1979.readiness(h("00 07 00 00"))["monitors"][0]["this_cycle"] is None   # no PID 41


def test_mode06_scaling_signed_and_unknown():
    tests = j1979.parse_mode06(h("46 01 01 16 03 E8 02 58 04 B0  01 81 96 FF 9C FF 38 00 64  01 82 F0 00 05 00 00 00 03"))
    t1, t2, t3 = tests
    assert t1["monitor"] == "oxygen sensor, bank 1 sensor 1" and t1["test"] == "rich to lean threshold voltage"
    assert (t1["value"], t1["min"], t1["max"], t1["unit"], t1["passed"]) == (60.0, 20.0, 80.0, "°C", True)
    assert (t2["value"], t2["min"], t2["max"], t2["passed"]) == (-10.0, -20.0, 10.0, True)   # signed 0x96
    assert t2["test"] == "manufacturer test 81"
    assert t3["value"] == "0x0005" and t3["unit"] == "" and t3["scaling"] == "F0" and t3["passed"] is False
    assert j1979.MIDS[0xA5] == "misfire, cylinder 4" and j1979.MIDS[0x46] == "oxygen sensor heater, bank 2 sensor 2"


def test_mode05_and_mode09():
    t = j1979.parse_mode05(h("45 01 02 5A 50 64"))
    assert t["monitor"] == "oxygen sensor, bank 1 sensor 2" and t["value"] == 0.45 and t["passed"]
    assert j1979.parse_mode05(h("45 05 05 10"))["min"] is None
    assert j1979.parse_mode05(h("45 05 05 10"), four_banks=True)["monitor"] == "oxygen sensor, bank 3 sensor 1"
    assert j1979.parse_mode09(0x0A, h("49 0A 01 45 43 4D 00 2D 45 6E 67 69 6E 65 43 6F 6E 74 72 6F 6C 00 00")) \
        == ["ECM-EngineControl"]
    assert j1979.parse_mode09(0x06, h("49 06 02 1A 2B 3C 4D 00 00 00 01")) == ["1A2B3C4D", "00000001"]
    ipt = j1979.parse_mode09(0x0B, h("49 0B 06 00 0A 00 14 00 03 00 05 00 01 00 02"))
    assert ipt == {"drive cycles": 10, "ignition cycles": 20,
                   "monitors": [{"name": "NMHC catalyst", "completed": 3, "conditions met": 5},
                                {"name": "NOx catalyst", "completed": 1, "conditions met": 2}]}


def test_report_data_from_the_demo_car():
    with Session.open("sim:demo") as s:
        d = Obd2(s.link).report_data(is_can(s.link))
    assert d["can"] and d["o2_tests"] is None
    assert [m["name"] for m in d["readiness"]["can:7E9"]["monitors"]] == ["comprehensive components"]
    failed = [t for t in d["monitor_tests"] if not t["passed"]]
    assert [(t["monitor"], t["test"]) for t in failed] == [("catalyst, bank 1", "manufacturer test 82")]
    misfire = [t["value"] for t in d["monitor_tests"] if t["monitor"] == "misfire, cylinder 2"]
    assert misfire == [1, 12]
    cur = {v["pid"]: v for v in d["current_data"]["values"]["can:7E8"]}
    assert cur["51"]["value"] == "gasoline" and cur["0C"]["value"] == 750 and "01" not in cur
    assert d["current_data"]["values"]["can:7E9"] == []
    info = d["vehicle_info"]["can:7E8"]
    assert info["ecu name"] == ["ECM-EngineControl"] and info["calibration ids"] == ["OBDMDEMO1234"]
    assert info["in-use performance"]["monitors"][0] == {"name": "catalyst, bank 1", "completed": 80,
                                                         "conditions met": 90}


class OldBusSim(SimLink):
    """A J1850 vehicle: mode 05 instead of the CAN form of mode 06."""

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        return {"protocol": "2", "name": "SAE J1850 VPW (10.4 kbaud)", "can500": False}


def test_older_bus_reads_mode05_not_mode06():
    link = OldBusSim({"can:7E0": {h("01 01"): h("41 01 00 07 65 00"), h("01 13"): h("41 13 03"),
                                  h("05 01 01"): h("45 01 01 5A 50 64"), h("05 05 02"): h("45 05 02 30 00 20")}})
    assert not is_can(link)
    d = Obd2(link).report_data(is_can(link))
    assert d["monitor_tests"] is None
    assert [(t["monitor"], t["passed"]) for t in d["o2_tests"]] == [
        ("oxygen sensor, bank 1 sensor 1", True), ("oxygen sensor, bank 1 sensor 2", False)]
    view = model.ReadView("old car", obd=model._obd({"obd_data": d}))
    page = render(view)
    assert "different format; see the oxygen sensor tests below" in page
    assert "2 test results, 1 outside its limits." in page


def test_report_sections_in_order_and_us_units(monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    with Session.open("sim:demo", profile="generic-obd2") as s:
        view = s.read_view()
    page = render(view)
    heads = ["<h2>Freeze frame</h2>", "<h2>Readiness monitors</h2>", "<h2>On-board monitor tests</h2>",
             "<h2>Oxygen sensor tests</h2>", "<h2>Current data</h2>", "<h2>Vehicle information</h2>"]
    assert [page.index(x) for x in heads] == sorted(page.index(x) for x in heads)
    assert "Not complete since codes were cleared: evaporative system." in page
    assert '<td><span class="bad">fail</span></td>' in page and "1 outside its limits" in page
    assert "<td>0.7496 lambda</td>" in page                       # rounded for display
    assert "<td>distance since codes cleared</td><td>311 mi</td>" in page
    assert "Not used on CAN vehicles" in page and "ECM-EngineControl" in page
    assert view.battery_v == 12.6 and "<span>battery 12.6 V</span>" in page   # through the GuardedLink


def test_older_capture_says_not_read_and_errors_are_shown():
    page = render(model.from_capture({"generic": {"dtcs": []}}))
    assert "Readiness monitors were not read." in page and "Vehicle information was not read." in page
    page = render(model.from_capture({"generic": {"dtcs": [], "obd_data": {
        "can": True, "readiness": {}, "monitor_tests_error": "BUS ERROR", "o2_tests": None,
        "current_data": {"values": {}, "other_supported": {}}, "vehicle_info": {}}}}))
    assert "No ECU reported readiness monitors." in page
    assert "On-board monitor tests could not be read: BUS ERROR." in page
    assert "No ECU reported current data." in page
