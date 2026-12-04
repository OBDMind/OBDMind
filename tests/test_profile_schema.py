"""Every shipped profile must pass the schema (profiles/schema.json) and the consistency checks."""

import pathlib
import textwrap

import pytest

from obdmind import validate

ROOT = pathlib.Path(__file__).resolve().parent.parent
pytest.importorskip("jsonschema")


def test_all_shipped_profiles_are_valid():
    assert validate.check_all([ROOT / "profiles"]) == {}


def test_template_is_valid():
    assert validate.check_file(ROOT / "profiles" / "_template" / "vehicle.yaml") == []


def _problems(tmp_path, text, name="x.yaml"):
    d = tmp_path / "p" / "acme"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_text(textwrap.dedent(text), encoding="utf-8")
    return validate.check_all([tmp_path / "p"])


def test_typo_and_bad_values_are_caught(tmp_path):
    pr = _problems(tmp_path, """
        id: acme-car
        modules:
          - {name: engine, adress: "can:7E0"}
          - {name: abs, address: "can:7G0", protocol: udp}
        service:
          status: [{name: odo, module: engine, did: 1234, type: u16}]
    """)
    errs = " | ".join(next(iter(pr.values())))
    assert "adress" in errs                        # unknown field (typo)
    assert "'address' is a required property" in errs
    assert "can:7G0" in errs and "udp" in errs
    assert "1234 is not of type 'string'" in errs  # an unquoted DID would be read as decimal


def test_consistency_checks(tmp_path):
    _problems(tmp_path, """
        id: acme-base
        modules: [{name: engine, address: "can:7E0"}]
    """, "base.yaml")
    pr = _problems(tmp_path, """
        id: acme-car
        extends: acme-base
        modules: [{name: abs}]
        service:
          reset:
            params: {km: distance}
            steps:
              - {module: engine, request: "2E 12 34 {miles:u16}"}
              - {module: ecu9, request: "22 12 34"}
    """)
    errs = " | ".join(v for vs in pr.values() for v in vs)
    assert "module 'abs' has no address" in errs
    assert "unknown module 'ecu9'" in errs
    assert "undeclared params: miles" in errs and "unused params: km" in errs


def test_extends_loop(tmp_path):
    _problems(tmp_path, "id: a\nextends: b\n", "a.yaml")
    pr = _problems(tmp_path, "id: b\nextends: a\n", "b.yaml")
    assert any("loop" in e for vs in pr.values() for e in vs)
