import csv
import pathlib

import pytest

from obdmind import cli, sensorlog
from obdmind.api import Session
from obdmind.errors import ObdMindError
from obdmind.links.base import Address
from obdmind.protocols import j1979
from obdmind.ui import model
from obdmind.ui.report import render

from test_menu import make


def _rows(path):
    with open(path, encoding="utf-8-sig", newline="") as f:
        return list(csv.reader(f))


def test_names_are_unique_and_cover_every_pid():
    names = list(j1979.SENSOR_NAMES.values())
    assert len(names) == len(set(names))
    assert set(j1979.PIDS) <= set(j1979.SENSOR_NAMES)
    assert set(j1979.BASIC) <= set(names)
    assert set(j1979.PIDS) <= set(j1979.PID_BYTES)


def test_an_answer_to_several_pids_is_split():
    # 41 | 0C 1A F8 (rpm 1726) | 0D 32 (50 km/h) | 05 7B (83 C)
    got = j1979.parse_multi(bytes.fromhex("41 0C 1A F8 0D 32 05 7B"))
    assert got == {0x0C: bytes.fromhex("1AF8"), 0x0D: bytes([0x32]), 0x05: bytes([0x7B])}
    assert j1979.decode(0x0C, got[0x0C])["value"] == 1726
    assert j1979.parse_multi(bytes.fromhex("41 0C 1A")) == {}          # cut short
    assert j1979.parse_multi(bytes.fromhex("7F 01 12")) == {}


def test_physical_addresses():
    assert sensorlog.physical("can:7E8").key() == Address.can(0x7E0).key()
    assert sensorlog.physical("can:18DAF110").tx == 0x18DA10F1
    assert sensorlog.physical("obd").scheme == "obd"


def test_available_and_choosing_sensors():
    with Session.open("sim:demo") as s:
        avail = sensorlog.available(s.link)
    names = [x.name for x in avail]
    assert "rpm" in names and "coolant" in names and all(x.ecu == "can:7E8" for x in avail[:3])
    basic = sensorlog.resolve("", avail)
    assert [x.name for x in basic] == [n for n in j1979.BASIC if n in names]
    assert len(sensorlog.resolve("all", avail)) == len(avail)
    picked = sensorlog.resolve("rpm, 05,0D,rpm", avail)                  # names, PIDs, no duplicates
    assert [x.name for x in picked] == ["rpm", "coolant", "speed"]
    with pytest.raises(ObdMindError, match="no sensor 'boost'"):
        sensorlog.resolve("boost", avail)
    with pytest.raises(ObdMindError, match="not supported by this vehicle"):
        sensorlog.resolve("oil_temp", avail)


def test_can_asks_up_to_six_pids_at_once():
    with Session.open("sim:demo") as s:
        sensors = sensorlog.resolve("basic", sensorlog.available(s.link))
        reader = sensorlog.Reader(s.link, sensors)
        values = reader.row()
    assert set(values) == {x.name for x in sensors}
    assert reader.multi == {"can:7E8": True}
    assert reader.requests == -(-len(sensors) // sensorlog.MULTI)      # 13 sensors: 3 requests


def test_an_ecu_that_refuses_several_pids_is_read_one_by_one():
    with Session.open("sim:demo") as s:
        s.link.inner.single_pid_only = True
        sensors = sensorlog.resolve("rpm,speed,coolant", sensorlog.available(s.link))
        reader = sensorlog.Reader(s.link, sensors)
        first = reader.row()
        n = reader.requests
        second = reader.row()
    assert reader.multi == {"can:7E8": False}
    assert set(first) == set(second) == {"rpm", "speed", "coolant"}
    assert reader.requests - n == 3                                     # one request per sensor now


def test_record_writes_a_csv_with_time_stamps_and_units(tmp_path, monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    out = tmp_path / "log.csv"
    with Session.open("sim:demo") as s:
        sensors = sensorlog.resolve("rpm,speed,coolant", sensorlog.available(s.link))
        r = sensorlog.record(s.link, sensors, out, every=0, max_rows=5)
    rows = _rows(out)
    assert rows[0] == ["time", "elapsed_s", "rpm", "speed (mph)", "coolant (°F)"]
    assert len(rows) == 6 and r["rows"] == 5
    t, elapsed, rpm, speed, coolant = rows[1]
    assert len(t) == len("2026-12-05 10:31:02.114") and float(elapsed) >= 0
    assert rpm == "750" and coolant == "122"                           # 50 C, whole numbers without .0


def test_ctrl_c_keeps_what_was_recorded(tmp_path):
    out = tmp_path / "log.csv"
    calls = []

    def progress(msg):
        calls.append(msg)
        if len(calls) == 3:
            raise KeyboardInterrupt

    with Session.open("sim:demo") as s:
        sensors = sensorlog.resolve("rpm", sensorlog.available(s.link))
        r = sensorlog.record(s.link, sensors, out, every=0, progress=progress)
    assert r["why"] == "stopped with Ctrl+C" and r["rows"] == 3 and len(_rows(out)) == 4
    assert "rows/s" in calls[0]


def test_stops_when_the_vehicle_stops_answering(tmp_path):
    ghost = sensorlog.Sensor("rpm", "engine speed", "rpm", 0x0C, "can:7EF")   # no ECU there
    with Session.open("sim:demo") as s:
        r = sensorlog.record(s.link, [ghost], tmp_path / "log.csv", every=0)
    assert r["rows"] == sensorlog.GIVE_UP and "stopped answering" in r["why"]


def test_times():
    assert sensorlog._seconds("90") == 90 and sensorlog._seconds("10m") == 600
    assert sensorlog._seconds("1.5h") == 5400 and sensorlog._seconds(None) is None
    with pytest.raises(ObdMindError):
        sensorlog._seconds("soon")


def test_log_command_lists_and_records(obdmind_home, capsys):
    assert cli.main(["--link", "sim:demo", "log", "--list"]) == 0
    out = capsys.readouterr().out
    assert "* rpm" in out and "  o2_1_voltage" in out
    assert cli.main(["--link", "sim:demo", "log", "rpm,speed", "--for", "0.3s"]) == 0
    (csvfile,) = (obdmind_home / "my-data" / "logs").glob("*.csv")
    rows = _rows(csvfile)
    assert rows[0][2:] == ["rpm", "speed (km/h)"] and len(rows) >= 2
    assert "rows in" in capsys.readouterr().out


def test_menu_record_asks_sensors_and_time():
    m, out, runs = make("8", "list", "rpm,speed", "5m", "", "8", "", "", "", "0")
    assert m.loop() == 0
    assert runs == [["--link", "sim:demo", "log", "--list"],
                    ["--link", "sim:demo", "log", "rpm,speed", "--for", "5m"],
                    ["--link", "sim:demo", "log"]]


def test_report_lists_the_sensors_to_record():
    with Session.open("sim:demo") as s:
        page = render(s.read_view())
    i = page.index("Sensors you can record")
    assert i > page.index("Vehicle information")                       # the last section
    assert "<code>rpm</code>" in page[i:] and "obdmind --link mx:auto log" in page[i:]
    older = render(model.from_capture({"vehicle": {}, "modules": []}))
    assert "The supported sensors were not read." in older
