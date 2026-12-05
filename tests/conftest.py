import pytest


@pytest.fixture(autouse=True)
def obdmind_home(tmp_path, monkeypatch):
    """Keep plans and the audit log of every test in a temporary folder; never use the network
    (the online VIN decoder): tests that need it pass a fake fetch."""
    monkeypatch.setenv("OBDMIND_HOME", str(tmp_path / "home"))
    monkeypatch.setenv("OBDMIND_OFFLINE", "1")
    monkeypatch.setenv("OBDMIND_REPORTS", str(tmp_path / "home" / "reports"))   # not the repo's reports/
    monkeypatch.setenv("OBDMIND_CAPTURES", str(tmp_path / "home" / "captures"))  # not the repo's captures/
    monkeypatch.setenv("OBDMIND_UNITS", "metric")    # tests check stored values; test_units covers US
    from obdmind import codes

    codes.reload()                       # code tables are cached per make
    yield tmp_path / "home"
    codes.reload()
