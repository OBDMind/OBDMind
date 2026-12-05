"""Features, the safety gate, plans, recording / replay and the MCP tools, on simulated vehicles."""

import copy
import json

import pytest

from obdmind import cli
from obdmind.api import Session
from obdmind.errors import NotAllowed
from obdmind.links import RecordingLink, SimLink, open_link
from obdmind.links.base import Address
from obdmind.mcp_server import Tools
from obdmind.plans import Plan, approve, run_plan


def test_generic_dtc_scan_and_identify():
    with Session.open("sim:demo") as s:
        info = s.identify()
        assert info["vin"] == "1OBDMINDDEMO00001"
        report = s.scan_dtcs()
    codes = report["modules"]["generic OBD-II"]["dtcs"]
    assert sorted(d["code"] for d in codes) == ["P0171", "P0420", "P0700"]
    assert report["total"] == 3


def test_reads_pass_changes_are_refused():
    with Session.open("sim:demo") as s:
        assert s.send_read_request("obd", "01 0C")["positive"]
        with pytest.raises(PermissionError):
            s.send_read_request("obd", "04")
        with pytest.raises(NotAllowed):
            s.link.request_all(Address.obd(), bytes([0x04]))


def test_motorrad_service_status_and_reset_plan(obdmind_home):
    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        assert s.identify()["vin"] == "WB10M1300RZ000001"
        st = s.service_status()
        assert st["next service date"]["value"] == "2026-06-15"
        assert st["distance to service"]["value"] == 8000
        assert st["odometer"]["value"] == 15000
        plan = s.plan_service_reset({"date": "2027-06-01", "km": 10000})
        assert [x.request for x in plan.changes()] == ["10 03", "2E E1 2C 01 06 07 EB", "2E E1 2D 27 10", "10 01"] * 2
        assert plan.verified                       # worked on a real bike, 2026-12-04

        with pytest.raises(NotAllowed):            # not approved
            run_plan(plan, s.link)
        approve(plan, "tester")
        unproven = copy.deepcopy(plan)
        unproven.verified = False
        with pytest.raises(NotAllowed):            # unverified recipe needs allow_unverified
            run_plan(unproven, s.link)
        results = run_plan(plan, s.link)
        assert all(r["ok"] for r in results) and len(results) == 14
        with pytest.raises(NotAllowed):            # authorization ended with the plan
            s.link.request(Address.bmw(0x12), bytes.fromhex("2EE12D2710"))

    audit = [json.loads(x) for x in (obdmind_home / "audit.jsonl").read_text().splitlines()]
    assert [e["event"] for e in audit].count("change") == 8
    assert Plan.load(plan.id).steps[3].request == "2E E1 2C 01 06 07 EB"


def test_recording_and_replay(tmp_path):
    rec = tmp_path / "car.jsonl"
    with Session(RecordingLink(open_link("sim:demo"), rec)) as s:
        s.scan_dtcs()
    replay = SimLink.from_file(rec)
    with Session(replay) as s:
        assert s.scan_dtcs()["total"] == 3


def test_mcp_tools_have_no_way_to_send_changes():
    t = Tools()
    t.connect("sim:motorrad-demo", "bmw-motorrad-r1250gs")
    assert t.service_status()["distance to service"]["value"] == 8000
    assert set(t.service_reset_parameters()) == {"date", "km"}
    out = t.plan_service_reset({"date": "2027-06-01", "km": 10000})
    assert "plan run" in out["next"]
    assert Plan.load(out["plan_id"]).approved_by is None
    with pytest.raises(PermissionError):
        t.send_read_request("engine", "2E E1 2D 27 10")
    assert t.read_did("engine", "F190")["ascii"] == "WB10M1300RZ000001"


def test_mcp_reads_the_freeze_frame(monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    t = Tools()
    t.connect("sim:demo")
    (f,) = t.read_freeze_frame()["freeze_frames"]
    assert f["code"] == "P0420" and "Catalytic converter" in f["description"]
    speed = next(v for v in f["values"] if v["pid"] == "0D")
    assert (speed["value"], speed["unit"], speed["shown"]) == (72, "km/h", "45 mph")
    generic = t.scan_dtcs()["modules"]["generic OBD-II"]
    assert [x["code"] for x in generic["freeze_frames"]] == ["P0420"]
    t.connect("sim:gmc-demo")
    assert t.read_freeze_frame() == {"freeze_frames": [], "note": "No freeze frame is stored (no ECU holds one for frame 0)."}


def test_cli_dtc_and_plan(capsys):
    assert cli.main(["--link", "sim:demo", "dtc"]) == 0
    assert "P0420" in capsys.readouterr().out
    assert cli.main(["--profile", "bmw-motorrad-r1250gs", "service", "plan", "date=2027-06-01", "km=10000"]) == 0
    out = capsys.readouterr().out
    assert "[CHANGE] bmw:12" in out and "plan run" in out
    assert cli.main(["profiles"]) == 0
    assert "bmw-z4-e89" in capsys.readouterr().out


def test_mcp_server_end_to_end():
    """The real MCP server, if the optional mcp package is installed."""
    pytest.importorskip("mcp")
    import asyncio

    from obdmind.mcp_server import build_server

    server = build_server(Tools("sim:motorrad-demo", "bmw-motorrad-r1250gs"))

    async def go():
        names = {t.name for t in await server.list_tools()}
        res = await server.call_tool("service_status", {})
        return names, res

    names, res = asyncio.run(go())
    assert {"scan_dtcs", "read_freeze_frame", "plan_service_reset", "send_read_request"} <= names
    assert not any("run" in n or "write" in n or "execute" in n for n in names)
    assert "8000" in str(res)


def test_plan_run_refuses_an_answer_piped_in(monkeypatch, capsys):
    import io
    import sys

    from obdmind.cli import main

    assert main(["clear"]) == 0                         # a plan in the test's own home folder
    monkeypatch.setattr(sys, "stdin", io.StringIO("yes\n"))
    assert main(["--link", "sim:demo", "plan", "run"]) == 1
    out = capsys.readouterr().out
    assert "needs a person at the keyboard" in out and "step 1: OK" not in out
