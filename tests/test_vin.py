import datetime

from obdmind import profiles, vin
from obdmind.cli import main

# A trimmed vPIC answer (DecodeVinValues) for a model-only VIN: no real vehicle.
VPIC_Z4 = {"Results": [{"Make": "BMW", "Manufacturer": "BMW AG", "Model": "Z4", "ModelYear": "2015",
                        "Trim": "sDrive28i", "BodyClass": "Roadster", "DisplacementL": "2.00",
                        "EngineCylinders": "4", "FuelTypePrimary": "Gasoline", "Series": "Not Applicable",
                        "ErrorCode": "0", "ErrorText": ""}]}
VPIC_X5 = {"Results": [{"Make": "BMW", "Model": "X5", "ModelYear": "2015", "ErrorCode": "0"}]}


def test_model_year_and_check_digit():
    assert vin.model_year("1G1YB2D70J5100000") == 2018          # North America: letter at 7 -> 2010s
    assert vin.model_year("1G1JC5SH4A4100000") == 2010
    assert vin.model_year("WBALL5C50FP000000", datetime.date(2026, 1, 1)) == 2015
    assert vin.model_year("WBALL5C50YP000000", datetime.date(2026, 1, 1)) == 2000   # 2030 is in the future
    assert vin.check_digit_ok("1M8GDM9AXKP042788") is True      # textbook example
    assert vin.check_digit_ok("1M8GDM9A1KP042788") is False
    assert vin.check_digit_ok("SHORT") is None


def test_offline_decode_never_contacts_vpic():
    def boom(url):
        raise AssertionError("network used")

    d = vin.decode("WBALL5C50FP000000", online=False, fetch=boom)
    assert d["make"] == "bmw" and d["year"] == 2015 and d["source"] == "offline"


def test_vpic_decode_cache_and_description(obdmind_home):
    calls = []

    def fake(url):
        calls.append(url)
        return VPIC_Z4

    d = vin.decode("WBALL5C50FP000000", online=True, fetch=fake)
    assert d["model"] == "Z4" and d["trim"] == "sDrive28i" and d["source"] == "vpic"
    assert "series" not in d                                    # "Not Applicable" dropped
    assert vin.describe(d) == "2015 BMW Z4 sDrive28i (2.0 L, Roadster)"
    vin.decode("WBALL5C50FP000000", online=True, fetch=fake)    # second time: from the cache
    assert len(calls) == 1 and (obdmind_home / "vin-cache.json").exists()


def test_network_failure_keeps_offline_result():
    def down(url):
        raise OSError("no route to host")

    d = vin.decode("WBALL5C50FP000000", online=True, fetch=down, use_cache=False)
    assert d["source"] == "offline" and d["year"] == 2015 and "vpic_error" in d


def test_profile_years_and_model_matching(tmp_path):
    f = tmp_path / "z4.yaml"
    f.write_text("id: test-z4\nname: Z4\nmake: bmw\n"
                 "match: {wmi: [WBA], years: [2009, 2016], model: '^Z4$'}\nmodules: []\n", encoding="utf-8")
    p = profiles.load(f)
    assert p.matches_vin("WBALL5C50FP000000")                          # offline: year fits, model unknown
    assert not p.matches_vin("WBALL5C50MP000000")                      # 2021: outside the years
    assert p.matches_vin("WBALL5C50FP000000", vin.parse_vpic(VPIC_Z4))
    assert not p.matches_vin("WBAKS4C50FP000000", vin.parse_vpic(VPIC_X5))   # online: an X5


def test_vin_command_offline(capsys):
    assert main(["--offline", "--json", "vin", "1G1YB2D70J5100000"]) == 0
    out = capsys.readouterr().out
    assert '"year": 2018' in out and "chevrolet-corvette-c7" in out
