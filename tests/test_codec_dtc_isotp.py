import pytest

from obdmind import codec
from obdmind.protocols import dtc, isotp


def test_codec_roundtrip():
    assert codec.decode("u16", bytes([0x1F, 0x40])) == 8000
    assert codec.decode("u16le", bytes([0x40, 0x1F])) == 8000
    assert codec.decode("s32", bytes([0, 0, 0x3A, 0x98])) == 15000
    assert codec.decode("date_dmy", bytes([15, 6, 0x07, 0xEA])) == "2026-06-15"
    assert codec.decode("u8", b"\x64", mul=1, div=2, add=-10) == 40
    assert codec.encode("date_dmy", "2027-06-01") == bytes([1, 6, 0x07, 0xEB])
    assert codec.render("2E E1 2D {km:u16}", {"km": 10000}) == bytes.fromhex("2EE12D2710")
    assert codec.template_params("2E {a:u8} {b:date_dmy}") == {"a": "u8", "b": "date_dmy"}
    with pytest.raises(KeyError):
        codec.render("2E {km:u16}", {})


def test_sae_and_parsers():
    assert dtc.sae(0x04, 0x20) == "P0420"
    assert dtc.sae(0x5D, 0xF0) == "C1DF0"
    assert dtc.sae(0xC1, 0x00) == "U0100"
    codes = dtc.parse_obd_mode(3, bytes.fromhex("43 02 04 20 01 71"))
    assert [c.code for c in codes] == ["P0420", "P0171"]
    uds = dtc.parse_uds_19_02(bytes.fromhex("59 02 FF 04 20 17 09"))
    assert uds[0].code == "P0420-17" and "confirmedDTC" in uds[0].flags
    kwp = dtc.parse_kwp_18(bytes.fromhex("58 02 5D F0 24 5E 20 60"))
    assert [c.raw for c in kwp] == ["5DF0", "5E20"]
    assert dtc.parse_kwp_18(bytes.fromhex("58 00")) == []


def test_isotp_reassembly_extended_and_normal():
    frames = [
        (0x629, bytes.fromhex("F1 10 0D 61 01 00 00 00")),
        (0x629, bytes.fromhex("F1 21 00 00 00 00 00 00")),
        (0x629, bytes.fromhex("F1 22 00 FF FF FF FF FF")),
    ]
    assert isotp.reassemble(frames, 0xF1)[0x629] == [bytes.fromhex("61 01") + bytes.fromhex("00" * 10 + "FF")]
    normal = [(0x7E8, bytes.fromhex("06 41 00 BE 3E B8 11 00")), (0x7E9, bytes.fromhex("03 43 00 00"))]
    out = isotp.reassemble(normal)
    assert out[0x7E8] == [bytes.fromhex("41 00 BE 3E B8 11")] and out[0x7E9] == [bytes.fromhex("43 00 00")]
