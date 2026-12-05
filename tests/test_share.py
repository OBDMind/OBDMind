import getpass
import json
import pathlib
import zipfile

import pytest

from obdmind import cli, menu, share
from obdmind.api import Session
from obdmind.errors import ObdMindError
from obdmind.plans import Plan, approve, run_plan

from test_menu import make


@pytest.fixture(autouse=True)
def no_explorer(monkeypatch):
    monkeypatch.setenv("OBDMIND_NO_EXPLORER", "1")


def _files(path) -> dict:
    with zipfile.ZipFile(path) as z:
        return {n: z.read(n).decode("utf-8") for n in z.namelist()}


def test_share_vehicle_zips_the_newest_scan_and_its_draft_profile(obdmind_home, capsys):
    with Session.open("sim:gmc-demo") as s:
        s.scan_vehicle()
    assert cli.main(["share", "vehicle", "--note", "2024 Sierra, owner's car"]) == 0
    out = capsys.readouterr().out
    assert share.DEV_EMAIL in out and "CC0" in out and "Nothing has been sent" in out
    (path,) = (obdmind_home / "my-data" / "to-send").glob("obdmind-vehicle-*.zip")
    files = _files(path)
    assert "README.txt" in files and "note.txt" in files
    assert any(n.startswith("capture/") for n in files)
    assert any(n.startswith("profile/") and n.endswith(".yaml") for n in files)
    assert "1GTDEMO0XRZ000001" not in "".join(files.values())      # the full VIN never


def test_share_vehicle_without_a_scan_says_what_to_do(obdmind_home):
    with pytest.raises(ObdMindError, match="scan the vehicle first"):
        share.vehicle()


def _run_a_service_plan(obdmind_home) -> Plan:
    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        plan = s.plan_service_reset({"date": "2027-06-01", "km": 10000}, "test")
        approve(plan, getpass.getuser())
        run_plan(plan, s.link, allow_unverified=True)
    plan.save()
    return plan


def test_a_run_plan_keeps_its_profile_and_answers(obdmind_home):
    plan = _run_a_service_plan(obdmind_home)
    again = Plan.load(plan.id)
    assert again.profile == "bmw-motorrad-r1250gs"
    assert again.results and all(r["ok"] for r in again.results) and again.ran_at


def test_share_recipe_zips_the_plan_its_result_and_the_own_profile(obdmind_home, monkeypatch):
    own = obdmind_home / "profiles" / "bmw"
    own.mkdir(parents=True)
    (own / "my-bike.yaml").write_text(
        "id: my-bike\nname: My bike\nmake: bmw\nextends: bmw-motorrad-r1250gs\n", encoding="utf-8")
    with Session.open("sim:motorrad-demo", profile="my-bike") as s:
        plan = s.plan_service_reset({"date": "2027-06-01", "km": 10000}, "test")
        approve(plan, getpass.getuser())
        run_plan(plan, s.link, allow_unverified=True)
    plan.save()
    r = share.recipe(note="service light went off")
    assert r["plan"] == plan.id and r["ok"]
    files = _files(r["path"])
    assert {"README.txt", "plan.json", "result.txt", "note.txt", "profile/my-bike.yaml"} <= set(files)
    assert "every step OK" in files["result.txt"] and "6E E1 2C" in files["result.txt"]
    assert json.loads(files["plan.json"])["profile"] == "my-bike"
    assert not any("motorrad-r1250gs.yaml" in n for n in files)        # shipped profiles are not sent
    user = getpass.getuser()
    if len(user) >= 3:
        assert user not in files["plan.json"]                           # approved_by is the user name


def test_share_recipe_of_a_plan_not_run(obdmind_home):
    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        plan = s.plan_service_reset({"date": "2027-06-01", "km": 10000}, "test")
    with pytest.raises(ObdMindError, match="not run yet"):
        share.recipe(plan.id)
    with pytest.raises(ObdMindError, match="no plan has been run"):
        share.recipe()


def test_a_plan_run_before_plans_kept_answers_is_found_in_the_audit_log(obdmind_home):
    plan = _run_a_service_plan(obdmind_home)
    d = plan.to_dict()
    d.pop("results"), d.pop("ran_at"), d.pop("profile")                  # as an older plan file
    (obdmind_home / "plans" / f"plan-{plan.id}.json").write_text(json.dumps(d), encoding="utf-8")
    assert share.recipe(plan.id)["ok"]


def test_scrub_hides_vin_home_and_user_name():
    user = getpass.getuser()
    text = share.scrub(f"WBA3A5C55FK123456 at {pathlib.Path.home()} by {user}")
    assert "WBA3A5C55FK******" in text and str(pathlib.Path.home()) not in text
    if len(user) >= 3:
        assert user not in text.replace("~", "")


def test_menu_send_asks_what_and_a_note():
    m, out, runs = make("7", "2", "light went off", "", "7", "1", "", "", "7", "x", "", "0")
    assert m.loop() == 0
    assert runs == [["share", "recipe", "--note", "light went off"], ["share", "vehicle"]]
    assert "Nothing made." in out
    assert any(k == "7" for k, _ in menu.ACTIONS)
