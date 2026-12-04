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
    assert list((obdmind_home / "reports").glob("*.html"))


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
    assert path.parent == obdmind_home / "captures" and '"kind": "profile-read"' in text
    assert "WB10J0000RZ000001" not in text and "codes" in text
