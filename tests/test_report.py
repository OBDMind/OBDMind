import pathlib

from obdmind.api import Session
from obdmind.cli import main
from obdmind.ui import model
from obdmind.ui.report import render, write_report


def test_read_view_of_a_car_without_profile_lists_modules_and_na():
    with Session.open("sim:gmc-demo") as s:
        view = s.read_view()
    assert view.method == "scan (no profile)"
    names = [m.name for m in view.modules]
    assert names[0] == "generic OBD-II" and len(names) >= 4
    codes = {c.code: c for m in view.modules for c in m.codes}
    assert codes["B3109-00"].description == model.NA                 # no table knows it
    page = render(view)
    assert "<td>generic OBD-II</td>" in page and '<span class="na">n/a</span>' in page
    assert "B3109-00" in page and "1GTDEMO0XRZ******" in page        # VIN serial hidden


def test_text_is_escaped():
    view = model.ReadView("Car <script>", modules=[model.ModuleView(
        "m<1>", "can:7E0", codes=[model.CodeView("P0420", "a & b")])])
    page = render(view)
    assert "<script>" not in page and "Car &lt;script&gt;" in page and "a &amp; b" in page


def test_capture_without_answers_and_duplicates():
    cap = {"time": "2026-12-04T09:41:00", "duration_s": 12.0, "link": "mx",
           "vehicle": {"vin": "WBALL5C50FP000000", "make": "bmw"},
           "generic": {"dtcs": []},
           "modules": [{"name": "dme", "address": "bmw:12",
                        "dtcs": [{"code": "3429", "raw": "3429", "source": "kwp 18", "status": 32}]},
                       {"name": "egs-again", "address": "can:7E1", "same_as": "bmw:18", "dtcs": []},
                       {"name": "module-20", "address": "bmw:20", "dtc_error": "NRC 0x11 serviceNotSupported"}],
           "missing_since_last_time": ["bmw:2B"]}
    view = model.from_capture(cap)
    assert view.title == "2015 BMW vehicle" and view.vin == "WBALL5C50FP******"
    assert [m.name for m in view.modules] == ["generic OBD-II", "dme", "module-20", "(seen before) bmw:2B"]
    dme = view.modules[1].codes[0]
    assert "Oil pressure" in dme.description and dme.state == "stored, not present now"
    assert view.modules[2].note.startswith("NRC") and not view.modules[3].answered


def test_report_command_writes_a_file(tmp_path, obdmind_home):
    out = tmp_path / "r.html"
    assert main(["--link", "sim:demo", "report", "--no-open", "--out", str(out)]) == 0
    page = out.read_text(encoding="utf-8")
    assert "Catalytic converter efficiency below threshold" in page and "trouble codes" in page
    assert main(["--link", "sim:demo", "report", "--no-open"]) == 0             # default folder
    assert list((obdmind_home / "my-data" / "reports").glob("*.html"))


def test_status_line_bar_and_plain_mode():
    import io

    from obdmind.ui.console import Status

    out = io.StringIO()
    with Status(stream=out, live=False) as st:
        st.say("probing 10 addresses")
        st.say("  ... 5/10")
        st.say("  found can:7E0 (7E 00)")
    assert out.getvalue().splitlines() == ["probing 10 addresses", "  found can:7E0 (7E 00)"]
    live = Status("connecting", stream=io.StringIO(), live=True)
    live.say("probing 10 addresses")
    live.say("  ... 5/10")
    assert "[##########..........] 5/10  probing 10 addresses" in live.line()
    live.done()
    quiet = io.StringIO()
    Status(stream=quiet, quiet=True).say("anything")
    assert quiet.getvalue() == ""


def test_report_on_an_older_bus_shows_the_bus_and_generic_codes_only():
    from obdmind.api import Session
    from obdmind.links.elm import ElmLink
    from obdmind.ui.report import render
    from test_elm import FakeVpwMx

    fake = FakeVpwMx()
    with Session(ElmLink(fake)) as s:
        view = s.read_view(scan=True)
    assert view.bus == "SAE J1850 VPW (10.4 kbaud)"
    assert [m.name for m in view.modules] == ["generic OBD-II"]
    assert [c.code for c in view.modules[0].codes] == ["P0133", "P0171"]
    assert any("Older vehicle bus" in n for n in view.notes)
    assert not any(c.startswith("3E") for c in fake.sent)          # no module search was sent
    assert "bus SAE J1850 VPW (10.4 kbaud)" in render(view)


def test_profile_read_saves_a_capture_without_the_vin(obdmind_home):
    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        msgs = []
        s.read_view(progress=msgs.append)
    saved = [m for m in msgs if m.startswith("capture: ")]
    assert len(saved) == 1
    path = pathlib.Path(saved[0][len("capture: "):])
    text = path.read_text(encoding="utf-8")
    assert path.parent == obdmind_home / "my-data" / "captures" and '"kind": "profile-read"' in text
    assert "WB10M1300RZ000001" not in text and "codes" in text


def test_report_from_a_profile_read_capture(obdmind_home):
    """--from takes a profile read's capture too, not only a scan's, and names modules from
    today's profile."""
    import json

    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        msgs = []
        live = s.read_view(progress=msgs.append)
    path = pathlib.Path([m for m in msgs if m.startswith("capture: ")][0][len("capture: "):])
    cap = json.loads(path.read_text(encoding="utf-8"))
    cap["codes"]["modules"]["module-60"] = cap["codes"]["modules"].pop("gateway")   # named since
    view = model.from_capture(cap)
    assert view.profile == "bmw-motorrad-r1250gs" and view.method == "code read (profile)"
    assert sorted(m.name for m in view.modules) == sorted(m.name for m in live.modules)
    assert sum(len(m.codes) for m in view.modules) == sum(len(m.codes) for m in live.modules)
    assert view.vin == live.vin and view.bus == live.bus
    assert "<html" in render(view).lower()


def test_freeze_frame_read_and_decoded():
    from obdmind.links.sim import SimLink
    from obdmind.protocols.obd2 import Obd2

    with Session.open("sim:demo") as s:
        frames = Obd2(s.link).freeze_frames()
    assert [(f["ecu"], f["code"]) for f in frames] == [("can:7E8", "P0420")]   # 7E9 holds none
    vals = {v["pid"]: v for v in frames[0]["values"]}
    assert vals["0C"]["value"] == 1700 and vals["05"]["value"] == 83 and vals["0D"]["unit"] == "km/h"
    assert vals["03"]["value"].startswith("closed loop") and vals["06"]["value"] == 3.1
    assert "02" not in vals                                   # the code itself is not a reading
    # an ECU that supports mode 02 but stored nothing answers code 0000; another one says NO DATA
    empty = SimLink({"can:7E0": {bytes.fromhex("020000"): bytes.fromhex("420000C0000000"),
                                 bytes.fromhex("020200"): bytes.fromhex("4202000000")}})
    assert Obd2(empty).freeze_frames() == []
    assert Obd2(SimLink({"can:7E0": {}})).freeze_frames() == []


def test_report_freeze_frame_section_in_us_units(monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    with Session.open("sim:demo", profile="generic-obd2") as s:
        view = s.read_view()
    assert view.method == "code read (profile)"
    (f,) = view.freeze_frames
    assert f.code == "P0420" and "Catalytic converter" in f.description
    page = render(view)
    assert page.index("<h2>Freeze frame</h2>") > page.index("</table>")       # after the code table
    assert "<td>coolant temperature</td><td>181.4°F</td>" in page
    assert "<td>vehicle speed</td><td>45 mph</td>" in page and "<td>engine speed</td><td>1700 rpm</td>" in page


def test_report_says_when_no_freeze_frame_is_stored_or_read():
    with Session.open("sim:gmc-demo") as s:
        view = s.read_view()
    assert view.freeze_frames == [] and "No freeze frame is stored." in render(view)
    old = model.from_capture({"generic": {"dtcs": []}})        # a capture from before freeze frames
    assert view.freeze_frames is not None and old.freeze_frames is None
    assert "The freeze frame was not read." in render(old)
    failed = model.from_capture({"generic": {"dtcs": [], "freeze_frames_error": "BUS ERROR"}})
    assert "could not be read: BUS ERROR" in render(failed)
