"""SGBD catalogue parsing and comparison, with a tiny made-up SGBD doc (no BMW data in the repo)."""

from obdmind.api import Session
from obdmind.catalog import sgbd

DOC = """# TESTECU

| ECU | Test engine computer |

### SG_FUNKTIONEN

| ARG | ID | RESULTNAME | INFO | EINHEIT | L/H | DATENTYP | NAME | MUL | DIV | ADD | SG_ADR | SERVICE | ARG_TABELLE | RES_TABELLE |
| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |
| SERVICE_DATE | 0xE12C | - | next service | - | - | - | - | - | - | - | - | 22;2E | - | RES_0xE12C_D |
| SERVICE_KM | 0xE12D | STAT_KM | km left | km | high | unsigned int | - | 1.0 | 1.0 | 0.0 | - | 22;2E | - | - |
| ROUTINE_ONLY | 0xA000 | - | x | - | - | - | - | - | - | - | - | 31 | - | - |

### RES_0xE12C_D

| RESULTNAME | INFO | EINHEIT | L/H | DATENTYP | MUL | DIV | ADD |
| --- | --- | --- | --- | --- | --- | --- | --- |
| STAT_DAY | day | - | high | signed char | 1.0 | 1.0 | 0.0 |
| STAT_MONTH | month | - | high | signed char | 1.0 | 1.0 | 0.0 |
| STAT_YEAR | year | - | high | signed int | 1.0 | 1.0 | 0.0 |
"""


def test_catalog_load_and_compare(tmp_path, monkeypatch):
    (tmp_path / "bmw" / "sgbd").mkdir(parents=True)
    (tmp_path / "bmw" / "sgbd" / "TESTECU.md").write_text(DOC, encoding="utf-8")
    monkeypatch.setenv("OBDMIND_DATA", str(tmp_path))
    cat = sgbd.load_catalog("testecu")
    assert [e["did"] for e in cat["dids"]] == [0xE12C, 0xE12D]
    with Session.open("sim:motorrad-demo", profile="bmw-motorrad-r1250gs") as s:
        r = s.compare_catalog("engine", "TESTECU")
    assert r["answered_count"] == 2
    date = r["answered"]["E12C SERVICE_DATE"]["fields"]
    assert [f["value"] for f in date] == [15, 6, 2026]
    assert r["answered"]["E12D SERVICE_KM"]["fields"][0]["value"] == 8000
