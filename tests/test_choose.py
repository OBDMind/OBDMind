"""Adapter menu at startup (no --link and no OBDMIND_LINK)."""

import pytest

from obdmind import cli
from obdmind.links import choose


def fake_candidates():
    return choose.candidates(enet=lambda: [("enet:169.254.1.2:hsfz", "BMW ENET cable: vehicle at 169.254.1.2")],
                             serial=lambda: [("mx:COM12", "COM12: Standard Serial over Bluetooth link")])


def test_menu_lists_enet_serial_and_the_demo():
    specs = [c[0] for c in fake_candidates()]
    assert specs == ["enet:169.254.1.2:hsfz", "mx:COM12", "sim:demo"]


def test_menu_picks_by_number_and_retries_bad_input():
    answers = iter(["x", "9", "2"])
    shown = []
    assert choose.ask(fake_candidates(), read=lambda _: next(answers), write=shown.append) == "mx:COM12"
    assert any("1 to 3" in s for s in shown)


def test_menu_enter_takes_the_only_adapter_and_stops_without_one():
    one = choose.candidates(enet=lambda: [], serial=lambda: [("mx:COM12", "COM12")])
    assert choose.ask(one, read=lambda _: "", write=lambda _: None) == "mx:COM12"
    none = choose.candidates(enet=lambda: [], serial=lambda: [])
    assert choose.ask(none, read=lambda _: "", write=lambda _: None) is None


def test_adapter_errors_do_not_break_the_menu():
    def broken():
        raise OSError("no network")
    assert [c[0] for c in choose.candidates(enet=broken, serial=lambda: [])] == ["sim:demo"]


def test_no_menu_without_a_keyboard(monkeypatch):
    monkeypatch.delenv("OBDMIND_LINK", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit, match="needs --link"):
        cli.main(["dtc"])


def test_bluetooth_ports_hide_the_incoming_one_and_name_an_obdlink():
    base = "BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&000"
    incoming = base + "0\7&9F78DD9&0&000000000000_00000000"
    obdlink = base + "2\7&9F78DD9&0&00043E90D1F0_C00000000"
    other = base + "2\7&9F78DD9&0&A0B1C2D3E4F5_C00000000"
    assert choose.serial_choice("COM11", "Standard Serial over Bluetooth link (COM11)", incoming) is None
    assert choose.serial_choice("COM12", "Standard Serial over Bluetooth link (COM12)", obdlink) == \
        ("mx:COM12", "COM12: OBDLink (OBD Solutions) adapter over Bluetooth")
    assert "A0B1C2D3E4F5" in choose.serial_choice("COM13", "x", other)[1]
    assert choose.serial_choice("COM3", "USB Serial Port (COM3)", "USB VID:PID=0403:6001") == ("mx:COM3", "COM3: USB Serial Port")
