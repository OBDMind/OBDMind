import pathlib

from obdmind import profiles

ROOT = pathlib.Path(__file__).resolve().parent.parent


def test_shipped_profiles_load():
    profs = profiles.all_profiles()
    assert {"generic-obd2", "bmw-z4-e89", "bmw-motorrad-r1250gs"} <= set(profs)
    gs = profs["bmw-motorrad-r1250gs"]
    assert gs.module("engine").address.key() == "bmw:12"
    assert gs.service["status"][1]["did"] == 0xE12D
    assert [p.id for p in profiles.for_vin("WB10J0000RZ000001")] == ["bmw-motorrad-r1250gs"]


def test_template_is_valid_but_not_listed():
    t = profiles.load(ROOT / "profiles" / "_template" / "vehicle.yaml")
    assert t.modules[0].address.key() == "can:7E0"
    assert "make-model-years" not in profiles.all_profiles()
