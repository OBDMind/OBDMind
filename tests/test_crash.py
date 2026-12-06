import pathlib
import zipfile

import pytest

from obdmind import cli, crash
from obdmind.api import Session
from obdmind.links.base import Address
from obdmind.links.elm import ElmLink

from test_elm import FakeMx


@pytest.fixture(autouse=True)
def crash_folder(tmp_path, monkeypatch):
    monkeypatch.setenv("OBDMIND_NO_EXPLORER", "1")
    crash.TRAFFIC.clear()
    crash.set_link(None)
    yield tmp_path / "home" / "my-data" / "to-send"
    crash.set_link(None)


def _zip(folder: pathlib.Path) -> dict:
    (path,) = folder.glob("obdmind-crash-*.zip")
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def test_a_bug_saves_one_zip_and_tells_what_is_in_it(crash_folder, monkeypatch, capsys):
    def boom(a):
        with Session.open("sim:demo") as s:
            s.identify()
            raise RuntimeError(f"bug near 1GTDEMA0RZ1234567 in {pathlib.Path.home() / 'x.py'}")

    monkeypatch.setattr(cli, "_dispatch", boom)
    assert cli.main(["--link", "sim:demo", "dtc"]) == 2
    err = capsys.readouterr().err
    assert crash.DEV_EMAIL in err and "obdmind-crash-" in err and "full VIN" in err
    files = _zip(crash_folder)
    assert set(files) == {"README.txt", "crash.txt", "adapter.txt", "traffic.txt"}
    assert "RuntimeError" in files["crash.txt"] and "obdmind --link sim:demo dtc" in files["crash.txt"]
    assert "1GTDEMA0RZ1******" in files["crash.txt"] and "1234567" not in files["crash.txt"]
    assert str(pathlib.Path.home()) not in "".join(files.values())
    assert "link: sim" in files["adapter.txt"]
    # the simulator keeps no raw traffic: the safety gate notes each request, VIN answers hidden
    assert "09 02 to obd -> (answer hidden" in files["traffic.txt"]


def test_known_errors_are_not_crashes(crash_folder, capsys):
    assert cli.main(["--link", "sim:no-such-scenario", "dtc"]) == 1
    assert not crash_folder.exists() or not list(crash_folder.iterdir())


def test_elm_traffic_and_adapter_identity_go_in_the_report(crash_folder):
    link = ElmLink(FakeMx())
    with Session(link) as s:
        s.link.request(Address.bmw(0x12), bytes.fromhex("22F190"))
        path = crash.write(ValueError("x"), ["report"])
    files = _zip(path.parent)
    assert "OBDLink MX BT r2.2" in files["adapter.txt"] and "STN1155" in files["adapter.txt"]
    assert "[mx] ATI ->" in files["traffic.txt"]
    assert "[mx] 22F190 -> (answer hidden" in files["traffic.txt"]
    assert "57 42" not in files["traffic.txt"]
    assert "to bmw:12" not in files["traffic.txt"]        # the ELM's raw traffic only, not twice


def test_my_data_folders(obdmind_home):
    from obdmind import paths

    root = obdmind_home / "my-data"
    assert paths.my_data() == root
    assert (paths.reports_dir(), paths.captures_dir(), paths.recordings_dir(), paths.to_send_dir()) == (
        root / "reports", root / "captures", root / "recordings", root / "to-send")
    assert crash.crash_dir() == root / "to-send"


def test_a_bare_recording_name_goes_to_my_data_and_replays_by_name(obdmind_home):
    with Session.open("sim:demo", record="car.jsonl") as s:
        s.identify()
    rec = obdmind_home / "my-data" / "recordings" / "car.jsonl"
    assert rec.is_file() and rec.read_text(encoding="utf-8").strip()
    with Session.open("sim:car.jsonl") as s:
        assert s.identify()["vin"]
