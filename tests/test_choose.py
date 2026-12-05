"""Adapter menu at startup (no --link and no OBDMIND_LINK)."""

import pytest

from obdmind import cli
from obdmind.links import choose


def fake_candidates():
    return choose.candidates(enet=lambda: [("enet:169.254.1.2:hsfz", "BMW ENET cable: vehicle at 169.254.1.2")],
                             serial=lambda: [("mx:COM12", "COM12: Standard Serial over Bluetooth link")])


def test_menu_lists_enet_serial_and_the_demo():
    specs = [c[0] for c in fake_candidates()]
    assert specs == ["enet:169.254.1.2:hsfz", "mx:COM12", "sim:demo", "sim:motorrad-demo"]


def test_obd_adapters_come_first_and_enter_takes_the_only_one():
    found = choose.candidates(enet=lambda: [], serial=lambda: [
        ("mx:COM3", "COM3: Keyspan USB Serial Port (other serial port: a USB OBD adapter, or some other device)"),
        ("mx:COM12", "COM12: OBDLink (OBD Solutions) adapter over Bluetooth")])
    assert [c[0] for c in found][:2] == ["mx:COM12", "mx:COM3"]
    shown = []
    assert choose.ask(found, read=lambda prompt: shown.append(prompt) or "", write=lambda _: None) == "mx:COM12"
    assert shown == ["Number [1]: "]


def test_menu_picks_by_number_and_retries_bad_input():
    answers = iter(["x", "9", "2"])
    shown = []
    assert choose.ask(fake_candidates(), read=lambda _: next(answers), write=shown.append) == "mx:COM12"
    assert any("1 to 4" in s for s in shown)


def test_menu_enter_takes_the_only_adapter_and_stops_without_one():
    one = choose.candidates(enet=lambda: [], serial=lambda: [("mx:COM12", "COM12")])
    assert choose.ask(one, read=lambda _: "", write=lambda _: None) == "mx:COM12"
    none = choose.candidates(enet=lambda: [], serial=lambda: [])
    assert choose.ask(none, read=lambda _: "", write=lambda _: None) is None


def test_adapter_errors_do_not_break_the_menu():
    def broken():
        raise OSError("no network")
    assert [c[0] for c in choose.candidates(enet=broken, serial=lambda: [])] == ["sim:demo", "sim:motorrad-demo"]


def test_no_menu_without_a_keyboard(monkeypatch):
    monkeypatch.delenv("OBDMIND_LINK", raising=False)
    monkeypatch.setattr("sys.stdin.isatty", lambda: False, raising=False)
    with pytest.raises(SystemExit, match="needs --link"):
        cli.main(["dtc"])


def test_bluetooth_ports_hide_the_incoming_one_and_name_an_obdlink():
    base = r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&000"
    incoming = base + "0\7&9F78DD9&0&000000000000_00000000"
    obdlink = base + "2\7&9F78DD9&0&00043E90D1F0_C00000000"
    other = base + "2\7&9F78DD9&0&A0B1C2D3E4F5_C00000000"
    assert choose.serial_choice("COM11", "Standard Serial over Bluetooth link (COM11)", incoming) is None
    assert choose.serial_choice("COM12", "Standard Serial over Bluetooth link (COM12)", obdlink) == \
        ("mx:COM12", "COM12: OBDLink (OBD Solutions) adapter over Bluetooth")
    assert "A0B1C2D3E4F5" in choose.serial_choice("COM13", "x", other)[1]
    assert choose.serial_choice("COM3", "USB Serial Port (COM3)", "USB VID:PID=0403:6001")[1].startswith(
        "COM3: USB Serial Port (other serial port")


def test_auto_finds_the_bluetooth_adapter_and_skips_other_ports():
    base = r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&000"
    ports = [("COM3", "USB VID:PID=06CD:0121"),                       # a USB serial device: never probed
             ("COM11", base + "0\7&1&0&000000000000_00000000"),     # Bluetooth incoming port
             ("COM14", base + "2\7&1&0&A0B1C2D3E4F5_C00000000"),    # another Bluetooth device
             ("COM12", base + "2\7&1&0&00043E90D1F0_C00000000")]    # an OBDLink
    assert choose.adapter_ports(ports) == ["COM12", "COM14"]         # OBD makers first
    tried = []
    assert choose.find_adapter(["COM12", "COM14"], lambda p: tried.append(p) or p == "COM14") == "COM14"
    assert tried == ["COM12", "COM14"]


def test_auto_explains_when_nothing_answers():
    from obdmind.errors import LinkError

    with pytest.raises(LinkError, match="tried COM12.*--link mx:COM<number>"):
        choose.find_adapter(["COM12"], lambda p: False)
    with pytest.raises(LinkError, match="no Bluetooth or OBD port"):
        choose.find_adapter([], lambda p: True)


def test_adapter_ports_on_any_computer():
    ports = [("/dev/ttyACM0", "USB VID:PID=2341:0042", "Arduino Mega 2560"),          # a dev board: skipped
             ("/dev/ttyUSB0", "USB VID:PID=0403:6015", "OBDLink SX"),                 # USB OBD adapter
             ("/dev/rfcomm0", "n/a", "n/a"),                                          # Linux Bluetooth
             ("/dev/cu.OBDLinkMX-STN-SPP", "n/a", "n/a"),                             # Mac Bluetooth
             ("/dev/cu.Bluetooth-Incoming-Port", "n/a", "n/a"),                       # Mac, not an adapter
             ("COM7", "USB VID:PID=303A:1001", "USB JTAG/serial debug unit")]         # Windows dev board
    found = choose.adapter_ports(ports)
    assert found[:2] == ["/dev/ttyUSB0", "/dev/cu.OBDLinkMX-STN-SPP"]                 # named OBD first
    assert "/dev/rfcomm0" in found and "/dev/cu.Bluetooth-Incoming-Port" in found
    assert "/dev/ttyACM0" not in found and "COM7" not in found


def test_adapter_ports_reads_this_computer():
    assert isinstance(choose.adapter_ports(), list)        # whatever ports this machine has


def test_paired_bluetooth_names_label_and_rank_ports():
    base = r"BTHENUM\{00001101-0000-1000-8000-00805F9B34FB}_LOCALMFG&0002\7&1&0&"
    names = {"00043E90D1F0": "OBDLink MX", "001DA5000001": "OBDII", "A0B1C2D3E4F5": "Headphones"}
    label = lambda dev, addr: choose.serial_choice(dev, "x", base + addr + "_C00000000", names)[1]
    assert label("COM12", "00043E90D1F0") == "COM12: OBDLink MX adapter over Bluetooth"
    assert label("COM13", "001DA5000001") == "COM13: OBDII adapter over Bluetooth"      # unknown maker, OBD name
    assert label("COM14", "A0B1C2D3E4F5") == "COM14: Bluetooth device Headphones"
    assert choose.likely_adapter(("mx:COM13", label("COM13", "001DA5000001")))
    ports = [("COM14", base + "A0B1C2D3E4F5_C00000000"), ("COM13", base + "001DA5000001_C00000000")]
    assert choose.adapter_ports(ports, names) == ["COM13", "COM14"]


def test_adapter_line_for_the_report():
    from obdmind.ui.model import ReadView, adapter_text
    from obdmind.ui.report import render

    info = {"hardware": "OBDLink MX r1.3", "firmware": "STN1155 v4.0.2", "elm": "ELM327 v1.3a"}
    assert adapter_text(info) == "OBDLink MX r1.3, firmware STN1155 v4.0.2 (ELM327 v1.3a)"
    assert adapter_text({"elm": "ELM327 v1.5", "paired name": "OBDII"}) == "OBDII (ELM327 v1.5)"
    assert adapter_text(None) == ""
    page = render(ReadView("car", link="mx", adapter=adapter_text(info)))
    assert "<span>adapter OBDLink MX r1.3, firmware STN1155 v4.0.2 (ELM327 v1.3a)</span>" in page
    assert "<span>adapter sim</span>" in render(ReadView("car", link="sim"))
