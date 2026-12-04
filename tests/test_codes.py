from obdmind import codes, features, profiles
from obdmind.cli import main
from obdmind.links.base import Address
from obdmind.links.sim import SimLink
from obdmind.protocols.dtc import Dtc


def test_explain_structure_without_tables():
    e = codes.explain("P0202-67")
    assert e["range"] == "generic" and e["subsystem"].startswith("fuel and air metering")
    assert e["failure_type"] == "signal incorrect after event"
    assert codes.explain("P1234")["range"] == "manufacturer"
    assert codes.explain("P3400")["range"] == "generic" and codes.explain("P3000")["range"] == "manufacturer"
    assert codes.explain("B3109-00")["range"] == "reserved"
    assert "not a standard code" in codes.explain("P0000-14")["category"]
    assert codes.explain("3429", "kwp 18")["form"] == "manufacturer number"


def test_state_in_words():
    assert codes.state(Dtc("P0420-00", "042000", "uds 19 02", 0x09)) == "active now, confirmed"
    assert codes.state(Dtc("P0420-00", "042000", "uds 19 02", 0x20)).startswith("failed since")
    assert codes.state(Dtc("3429", "3429", "kwp 18", 0x20)) == "stored, not present now"
    assert codes.state(Dtc("P0420", "0420", "obd mode 07")).startswith("pending")


def test_generic_table_only_answers_generic_ranges():
    t = codes.table("")
    assert t.lookup("P0420")["text"].startswith("Catalytic converter")
    assert t.lookup("P0202-67")["text"] == "Fuel injector circuit, cylinder 2"
    assert t.lookup("P0000-14") is None
    assert t.lookup("0420", "0420", source="kwp 18") is None      # a manufacturer number, not P0420


def test_make_table_is_per_module(monkeypatch):
    monkeypatch.setattr(codes, "_private_json", lambda make: [])     # your private data is not in CI
    codes.reload()
    t = codes.table("bmw")
    assert "Oil pressure" in t.lookup("3429", "3429", "dme", "kwp 18")["text"]
    assert t.lookup("3429", "3429", "egs", "kwp 18") is None


def test_user_notes_win_and_reach_the_code_read(obdmind_home):
    codes.add_user_code("bmw", "3429", "my own note", "dme", "seen after sensor swap")
    sim = SimLink({"bmw:12": {bytes.fromhex("18 02 FF FF"): bytes.fromhex("58 01 34 29 20")}})
    prof = profiles.load(profiles.get("bmw-z4-e89").path)
    prof.modules = [m for m in prof.modules if m.name == "dme"]
    r = features.scan_dtcs(sim, prof, generic=False)
    d = r["modules"]["dme"]["dtcs"][0]
    assert d["description"] == "my own note" and d["description_source"] == "your notes"
    assert d["state"] == "stored, not present now"
    codes.reload()


def test_codes_command(capsys):
    assert main(["codes", "P0301", "U0100"]) == 0
    out = capsys.readouterr().out
    assert "Misfire, cylinder 1" in out and "engine control module" in out


def test_code_tables_are_valid():
    from obdmind.validate import check_all

    probs = {k: v for k, v in check_all().items() if k.endswith("codes.yaml")}
    assert probs == {}
