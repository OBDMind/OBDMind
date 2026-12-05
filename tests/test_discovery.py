"""Scan without a profile (discovery.py) against the made-up GMC truck."""

import json
import pathlib

from obdmind import discovery, profiles, validate
from obdmind.api import Session
from obdmind.links import open_link


def test_make_from_vin():
    assert discovery.make_from_vin("1GTDEMO0XRZ000001") == "gm"
    assert discovery.make_from_vin("JTMW1RFV0KD000000") == "toyota"
    assert discovery.make_from_vin("WB10J0000ZZ000000") == "bmw"
    assert discovery.make_from_vin(None) == "unknown"
    assert discovery.mask_vin("1GTDEMO0XRZ000001") == "1GTDEMO0XRZ******"


def test_ranges_follow_the_make():
    names = lambda make: [r.name for r in discovery.plan_ranges(make)]
    assert any("GM" in n for n in names("gm")) and not any("29-bit" in n for n in names("gm"))
    assert any("29-bit" in n for n in names("honda"))
    b29 = list(discovery.BITS29.addresses())
    assert len(b29) == 255 and b29[0].key() == "can:18DA00F1" and b29[0].rx == 0x18DAF100


def test_scan_gmc_writes_capture_and_usable_profile(tmp_path, monkeypatch):
    with Session(open_link("sim:gmc-demo")) as s:
        r = s.scan_vehicle()
    cap = r["capture"]
    mods = {m["address"]: m for m in cap["modules"]}
    assert set(mods) == {"can:7E0", "can:7E2", "can:241/641", "can:24B/64B"}
    assert mods["can:7E0"]["name"] == "engine" and mods["can:7E0"]["protocol"] == "uds"
    assert [d["code"] for d in mods["can:7E0"]["dtcs"]] == ["P0171-00", "P0563-00"]
    bcm = mods["can:241/641"]
    assert bcm["protocol"] == "gmlan" and [d["code"] for d in bcm["dtcs"]] == ["B3109-00"]
    assert bcm["dtcs"][0]["status"] == 0x19 and bcm["dtcs"][0]["source"] == "gmlan a9"
    assert bcm["ident"]["1A C1 software module 1"]["text"] == "13519272"   # GM part number
    assert mods["can:24B/64B"]["protocol"] == "gmlan" and mods["can:24B/64B"]["dtcs"] == []
    text = pathlib.Path(r["files"]["capture"]).read_text(encoding="utf-8")
    assert "000001" not in text and json.loads(text)["vehicle"]["vin"] == "1GTDEMO0XRZ******"

    ppath = pathlib.Path(r["files"]["profile"])
    assert validate.check_all([ppath.parent.parent]) == {}
    found = profiles.for_vin("1GTDEMO0XRZ000001")
    assert [p.id for p in profiles.most_specific(found)] == ["gm-scan-1gtdemo0rz"]
    assert profiles.get("gm-scan-1gtdemo0rz").lineage == ["gm-scan-1gtdemo0rz", "gm-global-b"]  # inherits GM recipes

    # a hand-edited draft is not overwritten by the next scan
    ppath.write_text(ppath.read_text(encoding="utf-8").replace("# DRAFT", "# mine"), encoding="utf-8")
    with Session(open_link("sim:gmc-demo")) as s:
        r2 = s.scan_vehicle()
    assert "profile_kept" in r2["files"] and "profile" not in r2["files"]


def test_vin_only_ident_is_not_a_duplicate_and_module_vin_is_used():
    vin = {"22 F190 VIN": {"hex": "..", "text": "1GTDEMA0XRZ000001"}}
    mods = [{"address": "can:18DA11F1", "ident": dict(vin)}, {"address": "can:18DA18F1", "ident": dict(vin)}]
    discovery._mark_duplicates(mods)
    assert not any(m.get("same_as") for m in mods)          # engine and transmission share only the VIN
    assert discovery._vin_from_modules(mods) == "1GTDEMA0XRZ000001"
    assert discovery._vin_from_modules([{"ident": {"22 F190 VIN": {"text": "\xff" * 17}}}]) is None


def test_29_bit_obd_adds_the_29_bit_sweep():
    names = [r.name for r in discovery.plan_ranges("gm", obd29=True)]
    assert any("29-bit" in n for n in names)
