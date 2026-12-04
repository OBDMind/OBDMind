"""Units shown to people: US by default, metric on request; the vehicle always gets km."""

from obdmind import units


def test_us_by_default(monkeypatch):
    monkeypatch.delenv("OBDMIND_UNITS", raising=False)
    assert units.show(17350, "km") == (10781, "mi")       # R 1250 GS odometer vs. its US dashboard
    assert units.show(100, "km/h") == (62, "mph")
    assert units.show(90, "°C") == (194.0, "°F")
    assert units.show("2026-04-01", "") == ("2026-04-01", "")
    assert units.distance_params({"date": "2027-04-01", "mi": 6000}) == {"date": "2027-04-01", "km": 10000}
    assert "mi" in units.param_help({"date": "d", "km": "k"})


def test_metric(monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "metric")
    assert units.show(17350, "km") == (17350, "km")
    assert units.param_help({"date": "d", "km": "k"}) == {"date": "d", "km": "k"}
    assert units.distance_params({"km": 10000}) == {"km": 10000}
