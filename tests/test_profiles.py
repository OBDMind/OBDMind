import pathlib

from obdmind import profiles

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_shipped_profiles_load():
    profs = profiles.all_profiles()
    assert {"generic-obd2", "bmw-z4-e89", "bmw-motorrad-r1250gs"} <= set(profs)
    gs = profs["bmw-motorrad-r1250gs"]
    assert gs.module("engine").address.key() == "bmw:12"
    assert gs.service["status"][1]["did"] == 0xE12D
    assert gs.module("gateway").address.key() == "bmw:60"      # inherited from bmw-motorrad
    assert gs.lineage == ["bmw-motorrad-r1250gs", "bmw-motorrad"]


def best(vin):
    return [p.id for p in profiles.most_specific(profiles.for_vin(vin))]


def test_model_profile_wins_and_other_models_get_the_family():
    assert best("WB10M1300RZ000001") == ["bmw-motorrad-r1250gs"]
    assert best("WB10E1100RZ000001") == ["bmw-motorrad"]               # another BMW bike
    assert best("WBALL5C55FJ000001") == ["bmw-z4-e89"]                 # 2015 Z4
    assert best("WBA3A5C55FK000001") == ["bmw-cars-dcan"]              # 2015 3 Series
    assert best("1G1YY2D70H5000001") == ["chevrolet-corvette-c7"]      # 2017 Corvette
    assert best("1GNSKBKC5HR000001") == ["gm-global-a"]                # 2017 Chevrolet SUV
    assert best("1GT49PEY0RF000001") == ["gm-global-b"]                # 2024 GMC truck


def test_recipe_tested_only_on_listed_models():
    from obdmind import features

    params = {"date": "2027-06-01", "km": 10000}
    gs = features.plan_service_reset(profiles.get("bmw-motorrad-r1250gs"), params)
    assert gs.verified and "Tested on 2024 R 1250 GS Adventure" in gs.notes
    other = features.plan_service_reset(profiles.get("bmw-motorrad"), params)
    assert not other.verified and "not yet on this model" in other.notes
    assert [s.request for s in other.changes()] == [s.request for s in gs.changes()]   # same recipe


def test_clear_tested_on_shared_profiles():
    from obdmind import features

    z4 = features.plan_clear_dtcs(profiles.get("bmw-z4-e89"), ["dme"], generic=False)
    assert z4.verified and z4.steps[0].request == "14 FF FF"
    e90 = features.plan_clear_dtcs(profiles.get("bmw-cars-dcan"), ["dme"], generic=False)
    assert not e90.verified and "not yet on this model" in e90.notes
    c7 = features.plan_clear_dtcs(profiles.get("chevrolet-corvette-c7"), ["body-control"], generic=False)
    assert c7.verified and c7.steps[0].request == "04"
    gma = features.plan_clear_dtcs(profiles.get("gm-global-a"), ["body-control"], generic=False)
    assert not gma.verified


def test_generic_clear_needs_no_profile():
    from obdmind import features

    plan = features.plan_clear_dtcs(None)
    assert [s.request for s in plan.steps] == ["04"] and plan.verified


def test_template_is_valid_but_not_listed():
    t = profiles.load(ROOT / "profiles" / "_template" / "vehicle.yaml")
    assert t.modules[0].address.key() == "can:7E0"
    assert "make-model-years" not in profiles.all_profiles()


def test_profile_list_page_is_current():
    import importlib.util

    spec = importlib.util.spec_from_file_location("list_profiles", ROOT / "tools" / "list_profiles.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    page = (ROOT / "docs" / "profiles.md").read_text(encoding="utf-8")
    assert page == mod.render(), "docs/profiles.md is out of date: run python tools/list_profiles.py"
