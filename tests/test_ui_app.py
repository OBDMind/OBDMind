import json
import time
import urllib.error
import urllib.request

import pytest

from obdmind.ui.app import METHODS, Api
from obdmind.ui.app.server import make_server


@pytest.fixture
def api():
    a = Api()
    yield a
    a.close()


def _wait_recording(api, limit=10.0):
    t = time.monotonic()
    while api.record_state()["running"] and time.monotonic() - t < limit:
        time.sleep(0.05)
    return api.record_state()


def test_every_page_call_exists():
    for name in METHODS:
        assert callable(getattr(Api, name))


def test_connect_and_read(api):
    assert api.read_codes() == {"ok": False, "error": "connect to a vehicle first"}
    assert any(a["spec"] == "sim:demo" for a in api.adapters())
    r = api.connect("sim:demo")
    assert r["ok"] and r["battery"] == 12.6 and r["vin"].endswith("******")
    r = api.read_codes()
    assert r["ok"] and r["codes"] == 3 and "<html" in r["html"] and len(r["list"]) == 3
    bad = api.connect("mx:COM99")
    assert not bad["ok"] and "COM99" in bad["error"]
    assert api.read_codes()["ok"] is False                     # the failed connect left nothing open


def test_save_report(api, tmp_path):
    api.connect("sim:demo")
    assert api.save_report()["ok"] is False                     # nothing read yet
    api.read_codes()
    assert api.save_report() == {"ok": False, "download": True} # no window: the page downloads it
    api.save_dialog = lambda suggested: str(tmp_path / "r.html")
    assert api.save_report()["ok"] and "<html" in (tmp_path / "r.html").read_text(encoding="utf-8")
    api.save_dialog = lambda suggested: None
    assert api.save_report() == {"ok": False, "cancelled": True}


def test_one_operation_at_a_time(api):
    api.connect("sim:demo")
    api._lock.acquire()
    try:
        assert "busy" in api.read_codes()["error"]
        assert "busy" in api.record_start(["rpm"], 1)["error"]
    finally:
        api._lock.release()


def test_record_sensors_and_stop(api, obdmind_home):
    api.connect("sim:demo")
    s = api.sensors()
    assert s["ok"] and {"name": "rpm", "label": "engine speed", "unit": "rpm", "basic": True} in s["sensors"]
    r = api.record_start(["rpm", "speed"])                    # until stopped
    assert r["ok"] and r["sensors"] == ["rpm", "speed"]
    time.sleep(0.4)
    assert api.record_state()["running"] and "rows" in api.record_state()["text"]
    assert "busy" in api.read_codes()["error"]                 # the adapter is taken while recording
    api.record_stop()
    st = _wait_recording(api)
    assert not st["running"] and st["result"]["why"] == "stopped" and st["result"]["rows"] >= 1
    assert (obdmind_home / "my-data" / "logs").glob("*.csv")
    assert api.read_codes()["ok"]                              # free again
    assert api.record_start(["boost"])["error"].startswith("no sensor")


def test_clear_needs_yes_and_a_plan_shown_here(api, obdmind_home):
    api.connect("sim:demo")
    p = api.clear_plan()
    assert p["ok"] and p["changes"] == 1 and p["steps"][0]["request"] == "04"
    assert api.run_plan(p["id"], "y")["error"].startswith("not confirmed")
    assert "not shown in this window" in api.run_plan("deadbeef", "yes")["error"]
    r = api.run_plan(p["id"], " YES ")
    assert r["ok"] and r["results"] == [{"step": 1, "ok": True, "answer": "44"}]
    assert "not shown" in api.run_plan(p["id"], "yes")["error"]   # once only
    audit = [json.loads(x) for x in (obdmind_home / "audit.jsonl").read_text().splitlines()]
    assert [e["event"] for e in audit if e["event"] in ("plan-start", "change")] == ["plan-start", "change"]
    assert audit[[e["event"] for e in audit].index("plan-start")]["approved_by"].endswith("(obdmind ui)")


def test_open_folder_only_inside_my_data(api, monkeypatch):
    opened = []
    monkeypatch.setattr("subprocess.Popen", lambda args: opened.append(args))
    assert api.open_folder("C:/Windows")["error"] == "only files in my-data"
    assert api.open_folder("")["ok"] and opened


# -- the browser server ------------------------------------------------------------------------

def _post(url, name, args=(), token=None, headers=None):
    h = {"Content-Type": "application/json", **({"X-OBDMind-Token": token} if token else {}), **(headers or {})}
    req = urllib.request.Request(url + "/api/" + name, json.dumps({"args": list(args)}).encode(), h, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, None


@pytest.fixture
def served(api):
    import threading

    server, url = make_server(api)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    base, token = url.split("/?t=")
    yield base, token
    server.shutdown()
    server.server_close()


def test_browser_server_serves_the_page_with_its_token(served):
    base, token = served
    with urllib.request.urlopen(f"{base}/?t={token}") as r:
        page = r.read().decode()
    assert f'const TOKEN = "{token}"' in page
    for path in ("/", "/?t=wrong"):
        with pytest.raises(urllib.error.HTTPError):
            urllib.request.urlopen(base + path)


def test_browser_server_calls(served):
    base, token = served
    assert _post(base, "version", token=token)[1]
    assert _post(base, "connect", ["sim:demo"], token=token)[1]["ok"]
    assert _post(base, "read_codes", token=token)[1]["codes"] == 3


def test_browser_server_refuses_strangers(served):
    base, token = served
    assert _post(base, "version")[0] == 403                                      # no token
    assert _post(base, "version", token="guess")[0] == 403
    assert _post(base, "version", token=token, headers={"Origin": "https://evil.example"})[0] == 403
    assert _post(base, "version", token=token, headers={"Host": "evil.example"})[0] == 403   # DNS rebinding
    assert _post(base, "close", token=token)[0] == 404                           # not a page call
    assert _post(base, "_close", token=token)[0] == 404


def test_a_bug_gives_a_crash_report_not_a_dead_window(api, obdmind_home):
    def broken():
        raise RuntimeError("oops")

    r = api._run(broken, need_session=False)
    assert not r["ok"] and "endurodave.dev@gmail.com" in r["error"]
    assert list((obdmind_home / "my-data" / "to-send").glob("obdmind-crash-*.zip"))
    assert api._run(lambda: (_ for _ in ()).throw(ValueError("bad input")), need_session=False)["error"] == "bad input"


def test_scan_an_unknown_vehicle(api, obdmind_home):
    api.connect("sim:demo")
    r = api.read_codes(True)
    assert r["ok"] and r["codes"] == 3
    assert list((obdmind_home / "my-data" / "captures").glob("*scan*.json"))   # as obdmind scan


def test_clear_choose_modules(api):
    api.connect("sim:motorrad-demo")
    r = api.clear_plan()
    assert "engine" in r["modules"] and r["chosen"] == r["modules"] and r["generic"]
    only = api.clear_plan(["engine"], False)
    assert [s["module"] for s in only["steps"]] == ["bmw:12"]
    assert [s["request"] for s in api.clear_plan([], True)["steps"]] == ["04"]
    assert api.clear_plan([], False)["error"] == "nothing chosen to clear"


def test_service_reset_in_the_window(api, monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "metric")
    api.connect("sim:motorrad-demo")
    info = api.service_info()
    assert info["available"] and [p["name"] for p in info["params"]] == ["date", "km"]
    assert info["status"]["next service date"]["value"] == "2026-06-15"
    assert "date" in api.service_plan({"date": "soon", "km": "10000"})["error"]
    assert "whole number" in api.service_plan({"date": "2027-12-04", "km": "-5"})["error"]
    p = api.service_plan({"date": "12/04/2027", "km": "10,000"})            # US date, comma
    assert p["ok"] and p["changes"] == 8 and p["verified"]
    assert api.run_plan(p["id"], "no")["error"].startswith("not confirmed")
    assert api.run_plan(p["id"], "yes")["ok"]
    assert api.service_info()["status"]["next service date"]["value"] == "2027-12-04"   # read back


def test_no_service_recipe(api):
    api.connect("sim:demo")
    r = api.service_info()
    assert r["ok"] and not r["available"] and "BMW R 1250 GS / GSA (2019-2024)" in r["vehicles"]
    assert "no service-reset recipe" in api.service_plan({})["error"]


def test_send_to_the_developer(api, obdmind_home):
    assert api.share_options() == {"ok": True, "scan": "", "plans": []}
    assert "no vehicle scan yet" in api.share_make("vehicle")["error"]
    api.connect("sim:demo")
    api.read_codes(True)
    p = api.clear_plan()
    api.run_plan(p["id"], "yes")
    o = api.share_options()
    assert o["scan"] and o["plans"][0]["id"] == p["id"] and o["plans"][0]["ok"]
    v = api.share_make("vehicle", "", "a note")
    assert v["ok"] and v["path"].endswith(".zip") and v["email"] == "endurodave.dev@gmail.com"
    r = api.share_make("recipe", p["id"], "codes gone")
    assert r["ok"] and "obdmind-recipe-" in r["path"] and "It holds:" in r["message"]


def test_units_setting_is_saved_for_every_command(obdmind_home, monkeypatch):
    from obdmind import units

    monkeypatch.delenv("OBDMIND_UNITS")
    api = Api()                                         # started with no OBDMIND_UNITS on the computer
    assert units.system() == "us" and api.units() == {"system": "us", "env": "", "saved": "us"}
    monkeypatch.setenv("OBDMIND_UNITS", "us")          # restored after the test (set_units sets it)
    assert api.set_units("metric") == {"ok": True, "system": "metric", "env": ""}
    assert json.loads((obdmind_home / "settings.json").read_text())["units"] == "metric"
    monkeypatch.delenv("OBDMIND_UNITS")
    assert units.system() == "metric"                   # a new command reads the saved setting
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    assert units.system() == "us"                       # the environment variable still wins
    api.connect("sim:motorrad-demo")
    api.set_units("metric")
    assert api.service_info()["status"]["distance to service"]["unit"] == "km"   # the window: at once
    api.close()
