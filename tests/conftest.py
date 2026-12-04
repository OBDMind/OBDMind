import pytest


@pytest.fixture(autouse=True)
def obdmind_home(tmp_path, monkeypatch):
    """Keep plans and the audit log of every test in a temporary folder."""
    monkeypatch.setenv("OBDMIND_HOME", str(tmp_path / "home"))
    return tmp_path / "home"
