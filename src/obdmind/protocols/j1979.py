"""SAE J1979 / ISO 15031-5 decoding (generic OBD-II), no I/O: PIDs (modes 01 and 02),
readiness monitors (PIDs 01 and 41), on-board monitor test results (mode 06 on CAN), O2 sensor
test results (mode 05, older buses) and vehicle information (mode 09).

Values are in the vehicle's metric units; UIs convert them for display (units.show).
"""

from __future__ import annotations

import struct
from typing import Any, Callable, Dict, List, Optional, Tuple


def _u16(d: bytes, i: int = 0) -> int:
    return (d[i] << 8) | d[i + 1]


def _c(d: bytes) -> float:
    return d[0] - 40


def _pct(d: bytes) -> float:
    return round(d[0] * 100 / 255, 1)


def _trim(d: bytes) -> float:
    return round((d[0] - 128) * 100 / 128, 1)


# PID 03, byte A: what the fuel system was doing (one bit set; 0 = no fuel system 1).
FUEL_SYSTEM = {
    0x01: "open loop (engine not warm yet)", 0x02: "closed loop (oxygen sensor feedback)",
    0x04: "open loop (load or deceleration)", 0x08: "open loop (system fault)",
    0x10: "closed loop (with an oxygen sensor fault)",
}


def _fuel_system(d: bytes) -> str:
    return FUEL_SYSTEM.get(d[0], "not reported" if d[0] == 0 else f"0x{d[0]:02X}")


SECONDARY_AIR = {0x01: "upstream of the catalyst", 0x02: "downstream of the catalyst",
                 0x04: "from outside or off", 0x08: "pump on for diagnostics"}


def _secondary_air(d: bytes) -> str:
    return SECONDARY_AIR.get(d[0], f"0x{d[0]:02X}")


def _o2_present_2banks(d: bytes) -> str:
    """PID 13: bits 0-3 bank 1 sensors 1-4, bits 4-7 bank 2 sensors 1-4."""
    names = [f"bank {b // 4 + 1} sensor {b % 4 + 1}" for b in range(8) if d[0] & (1 << b)]
    return ", ".join(names) or "none"


def _o2_present_4banks(d: bytes) -> str:
    """PID 1D: two bits per bank, banks 1-4."""
    names = [f"bank {b // 2 + 1} sensor {b % 2 + 1}" for b in range(8) if d[0] & (1 << b)]
    return ", ".join(names) or "none"


OBD_STANDARD = {
    1: "OBD-II (California ARB)", 2: "OBD (US EPA)", 3: "OBD and OBD-II", 4: "OBD-I",
    5: "not OBD compliant", 6: "EOBD (Europe)", 7: "EOBD and OBD-II", 8: "EOBD and OBD",
    9: "EOBD, OBD and OBD-II", 10: "JOBD (Japan)", 11: "JOBD and OBD-II", 12: "JOBD and EOBD",
    13: "JOBD, EOBD and OBD-II", 17: "EMD", 18: "EMD+", 19: "heavy-duty OBD (child)",
    20: "heavy-duty OBD", 21: "WWH-OBD", 23: "HD EOBD stage I", 24: "HD EOBD stage I with NOx",
    25: "HD EOBD stage II", 26: "HD EOBD stage II with NOx", 28: "OBDBr-1 (Brazil)",
    29: "OBDBr-2 (Brazil)", 30: "KOBD (Korea)", 31: "IOBD I (India)", 32: "IOBD II (India)",
    33: "HD EOBD stage VI",
}

FUEL_TYPE = {
    0: "not available", 1: "gasoline", 2: "methanol", 3: "ethanol", 4: "diesel", 5: "LPG",
    6: "CNG", 7: "propane", 8: "electric", 9: "bi-fuel, running gasoline",
    10: "bi-fuel, running methanol", 11: "bi-fuel, running ethanol", 12: "bi-fuel, running LPG",
    13: "bi-fuel, running CNG", 14: "bi-fuel, running propane", 15: "bi-fuel, running electricity",
    16: "bi-fuel, running electric and combustion", 17: "hybrid gasoline", 18: "hybrid ethanol",
    19: "hybrid diesel", 20: "hybrid electric", 21: "hybrid electric and combustion",
    22: "hybrid regenerative", 23: "bi-fuel, running diesel",
}


def _enum(table: Dict[int, str]) -> Callable[[bytes], str]:
    return lambda d: table.get(d[0], f"code {d[0]}")


# Mode 01 / 02 PIDs: (name, unit, decoder of the data bytes). Bitmap PIDs (00, 20, 40...),
# PIDs 01 / 41 (readiness, decoded on their own) and 02 (freeze-frame code) are not listed.
PIDS: Dict[int, Tuple[str, str, Callable[[bytes], Any]]] = {
    0x03: ("fuel system status", "", _fuel_system),
    0x04: ("engine load", "%", _pct),
    0x05: ("coolant temperature", "°C", _c),
    0x06: ("short-term fuel trim, bank 1", "%", _trim),
    0x07: ("long-term fuel trim, bank 1", "%", _trim),
    0x08: ("short-term fuel trim, bank 2", "%", _trim),
    0x09: ("long-term fuel trim, bank 2", "%", _trim),
    0x0A: ("fuel pressure", "kPa", lambda d: d[0] * 3),
    0x0B: ("intake manifold pressure", "kPa", lambda d: d[0]),
    0x0C: ("engine speed", "rpm", lambda d: _u16(d) / 4),
    0x0D: ("vehicle speed", "km/h", lambda d: d[0]),
    0x0E: ("ignition timing advance", "° before TDC", lambda d: d[0] / 2 - 64),
    0x0F: ("intake air temperature", "°C", _c),
    0x10: ("mass air flow", "g/s", lambda d: _u16(d) / 100),
    0x11: ("throttle position", "%", _pct),
    0x12: ("secondary air", "", _secondary_air),
    0x13: ("oxygen sensors present", "", _o2_present_2banks),
    0x1C: ("OBD standard", "", _enum(OBD_STANDARD)),
    0x1D: ("oxygen sensors present", "", _o2_present_4banks),
    0x1E: ("power take-off", "", lambda d: "active" if d[0] & 1 else "not active"),
    0x1F: ("run time since start", "s", lambda d: _u16(d)),
    0x21: ("distance with MIL on", "km", lambda d: _u16(d)),
    0x22: ("fuel rail pressure (relative to manifold)", "kPa", lambda d: round(_u16(d) * 0.079, 1)),
    0x23: ("fuel rail pressure", "kPa", lambda d: _u16(d) * 10),
    0x2C: ("commanded EGR", "%", _pct),
    0x2D: ("EGR error", "%", lambda d: round(d[0] * 100 / 128 - 100, 1)),
    0x2E: ("commanded evaporative purge", "%", _pct),
    0x2F: ("fuel level", "%", _pct),
    0x30: ("warm-ups since codes cleared", "", lambda d: d[0]),
    0x31: ("distance since codes cleared", "km", lambda d: _u16(d)),
    0x32: ("evaporative system vapor pressure", "Pa", lambda d: struct.unpack(">h", d[:2])[0] / 4),
    0x33: ("barometric pressure", "kPa", lambda d: d[0]),
    0x3C: ("catalyst temperature, bank 1 sensor 1", "°C", lambda d: round(_u16(d) / 10 - 40, 1)),
    0x3D: ("catalyst temperature, bank 2 sensor 1", "°C", lambda d: round(_u16(d) / 10 - 40, 1)),
    0x3E: ("catalyst temperature, bank 1 sensor 2", "°C", lambda d: round(_u16(d) / 10 - 40, 1)),
    0x3F: ("catalyst temperature, bank 2 sensor 2", "°C", lambda d: round(_u16(d) / 10 - 40, 1)),
    0x42: ("control module voltage", "V", lambda d: _u16(d) / 1000),
    0x43: ("absolute load", "%", lambda d: round(_u16(d) * 100 / 255, 1)),
    0x44: ("commanded air-fuel equivalence ratio (lambda)", "", lambda d: round(_u16(d) * 2 / 65536, 3)),
    0x45: ("relative throttle position", "%", _pct),
    0x46: ("ambient air temperature", "°C", _c),
    0x47: ("absolute throttle position B", "%", _pct),
    0x48: ("absolute throttle position C", "%", _pct),
    0x49: ("accelerator pedal position D", "%", _pct),
    0x4A: ("accelerator pedal position E", "%", _pct),
    0x4B: ("accelerator pedal position F", "%", _pct),
    0x4C: ("commanded throttle actuator", "%", _pct),
    0x4D: ("time run with MIL on", "min", lambda d: _u16(d)),
    0x4E: ("time since codes cleared", "min", lambda d: _u16(d)),
    0x51: ("fuel type", "", _enum(FUEL_TYPE)),
    0x52: ("ethanol fuel", "%", _pct),
    0x53: ("evaporative system vapor pressure (absolute)", "kPa", lambda d: round(_u16(d) / 200, 2)),
    0x59: ("fuel rail absolute pressure", "kPa", lambda d: _u16(d) * 10),
    0x5A: ("relative accelerator pedal position", "%", _pct),
    0x5B: ("hybrid battery remaining life", "%", _pct),
    0x5C: ("engine oil temperature", "°C", _c),
    0x5D: ("fuel injection timing", "°", lambda d: round(_u16(d) / 128 - 210, 2)),
    0x5E: ("engine fuel rate", "L/h", lambda d: _u16(d) / 20),
    0x61: ("driver's demand engine torque", "%", lambda d: d[0] - 125),
    0x62: ("actual engine torque", "%", lambda d: d[0] - 125),
    0x63: ("engine reference torque", "Nm", lambda d: _u16(d)),
    0xA6: ("odometer", "km", lambda d: round(struct.unpack(">I", d[:4])[0] / 10, 1)),
}
# Oxygen sensors 1-8: which bank and position each number is depends on PID 13 or 1D (above).
for _n in range(8):
    PIDS[0x14 + _n] = (f"oxygen sensor {_n + 1} voltage", "V", lambda d: round(d[0] / 200, 3))
    PIDS[0x24 + _n] = (f"oxygen sensor {_n + 1} lambda (wide range)", "", lambda d: round(_u16(d) * 2 / 65536, 3))
    PIDS[0x34 + _n] = (f"oxygen sensor {_n + 1} current (wide range)", "mA",
                       lambda d: round(_u16(d, 2) / 256 - 128, 2))


# Short names for recording (obdmind log): what people type, and the CSV column names. Keep them
# stable: scripts and spreadsheets use them.
SENSOR_NAMES: Dict[int, str] = {
    0x03: "fuel_system", 0x04: "load", 0x05: "coolant", 0x06: "stft1", 0x07: "ltft1",
    0x08: "stft2", 0x09: "ltft2", 0x0A: "fuel_pressure", 0x0B: "map", 0x0C: "rpm", 0x0D: "speed",
    0x0E: "timing", 0x0F: "intake_temp", 0x10: "maf", 0x11: "throttle", 0x12: "secondary_air",
    0x13: "o2_present", 0x1C: "obd_standard", 0x1D: "o2_present_4banks", 0x1E: "pto",
    0x1F: "run_time", 0x21: "mil_distance", 0x22: "fuel_rail_rel", 0x23: "fuel_rail",
    0x2C: "egr_cmd", 0x2D: "egr_error", 0x2E: "evap_purge", 0x2F: "fuel_level", 0x30: "warmups",
    0x31: "distance_since_clear", 0x32: "evap_pressure", 0x33: "baro", 0x3C: "cat_temp_b1s1",
    0x3D: "cat_temp_b2s1", 0x3E: "cat_temp_b1s2", 0x3F: "cat_temp_b2s2", 0x42: "voltage",
    0x43: "abs_load", 0x44: "lambda_cmd", 0x45: "rel_throttle", 0x46: "ambient_temp",
    0x47: "throttle_b", 0x48: "throttle_c", 0x49: "pedal_d", 0x4A: "pedal_e", 0x4B: "pedal_f",
    0x4C: "throttle_cmd", 0x4D: "mil_time", 0x4E: "time_since_clear", 0x51: "fuel_type",
    0x52: "ethanol", 0x53: "evap_pressure_abs", 0x59: "fuel_rail_abs", 0x5A: "rel_pedal",
    0x5B: "hybrid_battery", 0x5C: "oil_temp", 0x5D: "injection_timing", 0x5E: "fuel_rate",
    0x61: "torque_demand", 0x62: "torque", 0x63: "torque_ref", 0xA6: "odometer",
}
for _n in range(8):
    SENSOR_NAMES[0x14 + _n] = f"o2_{_n + 1}_voltage"
    SENSOR_NAMES[0x24 + _n] = f"o2_{_n + 1}_lambda"
    SENSOR_NAMES[0x34 + _n] = f"o2_{_n + 1}_current"

# The basic set: supported on nearly every OBD-II vehicle (each is used only where the vehicle
# says it supports it; a car has a MAF sensor or a MAP sensor, often not both).
BASIC = ["rpm", "speed", "coolant", "intake_temp", "load", "throttle", "maf", "map", "stft1",
         "ltft1", "timing", "voltage", "fuel_level", "baro"]

# Data bytes after the PID in an answer: needed to split an answer to several PIDs at once.
PID_BYTES: Dict[int, int] = {p: 1 for p in PIDS}
for _p in (0x03, 0x0C, 0x10, 0x1F, 0x21, 0x22, 0x23, 0x31, 0x32, 0x3C, 0x3D, 0x3E, 0x3F, 0x42,
           0x43, 0x44, 0x4D, 0x4E, 0x53, 0x59, 0x5D, 0x5E, 0x63):
    PID_BYTES[_p] = 2
for _n in range(8):
    PID_BYTES[0x14 + _n] = 2
    PID_BYTES[0x24 + _n] = 4
    PID_BYTES[0x34 + _n] = 4
PID_BYTES[0xA6] = 4


def parse_multi(pdu: bytes) -> Dict[int, bytes]:
    """A mode 01 answer to one or several PIDs (CAN allows up to 6 per request):
    41 <pid> <data> <pid> <data> ... -> {pid: data}. Stops at a PID whose length is unknown."""
    out: Dict[int, bytes] = {}
    if not pdu or pdu[0] != 0x41:
        return out
    i = 1
    while i < len(pdu):
        pid = pdu[i]
        n = PID_BYTES.get(pid)
        if n is None or i + 1 + n > len(pdu):
            break
        out[pid] = pdu[i + 1:i + 1 + n]
        i += 1 + n
    return out


def decode(pid: int, data: bytes) -> Dict[str, Any]:
    """One PID's value as {"pid", "name", "value", "unit"}; hex when the PID is not in PIDS or
    its answer is too short."""
    name, unit, fn = PIDS.get(pid, (f"PID {pid:02X}", "", None))
    try:
        value = fn(data) if fn else data.hex(" ").upper()
    except (IndexError, struct.error):
        value, unit = data.hex(" ").upper(), ""
    return {"pid": f"{pid:02X}", "name": name, "value": value, "unit": unit}


# -- readiness monitors (PID 01: since codes were cleared; PID 41: this drive cycle) -----------

CONTINUOUS = ("misfire", "fuel system", "comprehensive components")   # byte B bits 0-2
SPARK = ("catalyst", "heated catalyst", "evaporative system", "secondary air system",
         "A/C refrigerant", "oxygen sensor", "oxygen sensor heater", "EGR / VVT system")
COMPRESSION = ("NMHC catalyst", "NOx / SCR aftertreatment", "", "boost pressure", "",
               "exhaust gas sensor", "particulate filter", "EGR / VVT system")


def readiness(pid01: bytes, pid41: Optional[bytes] = None) -> Dict[str, Any]:
    """Decode the 4 data bytes of PID 01 (and of PID 41 when the ECU has it).
    Since codes were cleared: "complete", "not complete"; unsupported monitors are left out.
    This drive cycle: "complete", "not complete", "disabled", or None without PID 41."""
    a, b, c, d = pid01[:4]
    diesel = bool(b & 0x08)
    monitors = []

    def add(name: str, kind: str, sup: bool, inc: bool, cyc: Optional[str]) -> None:
        if sup and name:
            monitors.append({"name": name, "kind": kind, "since_clear": "not complete" if inc else "complete",
                             "this_cycle": cyc})

    def cycle(en_byte: int, inc_byte: int, bit: int) -> Optional[str]:
        if pid41 is None:
            return None
        if not en_byte & (1 << bit):
            return "disabled"
        return "not complete" if inc_byte & (1 << bit) else "complete"

    b41, c41, d41 = (pid41[1], pid41[2], pid41[3]) if pid41 is not None and len(pid41) >= 4 else (0, 0, 0)
    if pid41 is not None and len(pid41) < 4:
        pid41 = None
    for i, name in enumerate(CONTINUOUS):
        add(name, "continuous", bool(b & (1 << i)), bool(b & (1 << (i + 4))), cycle(b41, b41 >> 4, i))
    for i, name in enumerate(COMPRESSION if diesel else SPARK):
        add(name, "non-continuous", bool(c & (1 << i)), bool(d & (1 << i)), cycle(c41, d41, i))
    return {"mil_on": bool(a & 0x80), "dtc_count": a & 0x7F,
            "ignition": "compression (diesel)" if diesel else "spark", "monitors": monitors}


# -- on-board monitor test results (mode 06, CAN format) ----------------------------------------

def _o2_mids(base: int, what: str) -> Dict[int, str]:
    return {base + i: f"{what}, bank {i // 4 + 1} sensor {i % 4 + 1}" for i in range(16)}


MIDS: Dict[int, str] = {
    **_o2_mids(0x01, "oxygen sensor"),
    0x21: "catalyst, bank 1", 0x22: "catalyst, bank 2", 0x23: "catalyst, bank 3", 0x24: "catalyst, bank 4",
    0x31: "EGR / VVT, bank 1", 0x32: "EGR / VVT, bank 2", 0x33: "EGR / VVT, bank 3", 0x34: "EGR / VVT, bank 4",
    0x35: "VVT, bank 1", 0x36: "VVT, bank 2", 0x37: "VVT, bank 3", 0x38: "VVT, bank 4",
    0x39: "evaporative system (cap off, 0.150 inch)", 0x3A: "evaporative system (0.090 inch leak)",
    0x3B: "evaporative system (0.040 inch leak)", 0x3C: "evaporative system (0.020 inch leak)",
    0x3D: "purge flow",
    **_o2_mids(0x41, "oxygen sensor heater"),
    0x61: "heated catalyst, bank 1", 0x62: "heated catalyst, bank 2", 0x63: "heated catalyst, bank 3",
    0x64: "heated catalyst, bank 4",
    0x71: "secondary air 1", 0x72: "secondary air 2", 0x73: "secondary air 3", 0x74: "secondary air 4",
    0x81: "fuel system, bank 1", 0x82: "fuel system, bank 2", 0x83: "fuel system, bank 3",
    0x84: "fuel system, bank 4", 0x85: "boost pressure control, bank 1", 0x86: "boost pressure control, bank 2",
    0x90: "NOx adsorber, bank 1", 0x91: "NOx adsorber, bank 2",
    0x98: "NOx / SCR catalyst, bank 1", 0x99: "NOx / SCR catalyst, bank 2",
    0xA1: "misfire, all cylinders",
    **{0xA2 + i: f"misfire, cylinder {i + 1}" for i in range(12)},
    0xB0: "particulate filter, bank 1", 0xB1: "particulate filter, bank 2",
}

# Standard test IDs; 0x80 and up are the manufacturer's own.
TIDS: Dict[int, str] = {
    0x01: "rich to lean threshold voltage", 0x02: "lean to rich threshold voltage",
    0x03: "low voltage for switch time", 0x04: "high voltage for switch time",
    0x05: "rich to lean switch time", 0x06: "lean to rich switch time",
    0x07: "minimum voltage", 0x08: "maximum voltage", 0x09: "time between transitions",
    0x0A: "sensor period", 0x0B: "misfire count, average of the last 10 drive cycles",
    0x0C: "misfire count, last or current drive cycle",
}

# Unit and scaling IDs: (scale, unit, offset); 0x81 and up are signed.
UAS: Dict[int, Tuple[float, str, float]] = {
    0x01: (1, "", 0), 0x02: (0.1, "", 0), 0x03: (0.01, "", 0), 0x04: (0.001, "", 0),
    0x05: (0.0000305, "", 0), 0x06: (0.000305, "", 0), 0x07: (0.25, "rpm", 0), 0x08: (0.01, "km/h", 0),
    0x09: (1, "km/h", 0), 0x0A: (0.122, "mV", 0), 0x0B: (0.001, "V", 0), 0x0C: (0.01, "V", 0),
    0x0D: (0.00390625, "mA", 0), 0x0E: (0.001, "A", 0), 0x0F: (0.01, "A", 0), 0x10: (1, "ms", 0),
    0x11: (100, "ms", 0), 0x12: (1, "s", 0), 0x13: (1, "mΩ", 0), 0x14: (1, "Ω", 0), 0x15: (1, "kΩ", 0),
    0x16: (0.1, "°C", -40), 0x17: (0.01, "kPa", 0), 0x18: (0.0117, "kPa", 0), 0x19: (0.079, "kPa", 0),
    0x1A: (1, "kPa", 0), 0x1B: (10, "kPa", 0), 0x1C: (0.01, "°", 0), 0x1D: (0.5, "°", 0),
    0x1E: (0.0000305, "lambda", 0), 0x1F: (0.05, "air-fuel ratio", 0), 0x20: (0.00390625, "", 0),
    0x21: (1, "mHz", 0), 0x22: (1, "Hz", 0), 0x23: (1, "kHz", 0), 0x24: (1, "counts", 0),
    0x25: (1, "km", 0), 0x26: (0.1, "mV/ms", 0), 0x27: (0.01, "g/s", 0), 0x28: (1, "g/s", 0),
    0x29: (0.25, "Pa/s", 0), 0x2A: (0.001, "kg/h", 0), 0x2B: (1, "switches", 0), 0x2C: (0.01, "g/cyl", 0),
    0x2D: (0.01, "mg/stroke", 0), 0x2F: (0.01, "%", 0), 0x30: (0.001526, "%", 0), 0x31: (0.001, "L", 0),
    0x32: (0.0000305, "in", 0), 0x33: (0.00024414, "lambda", 0), 0x34: (1, "min", 0),
    0x35: (10, "ms", 0), 0x36: (0.01, "g", 0), 0x37: (0.1, "g", 0), 0x38: (1, "g", 0),
    0x39: (0.01, "%", -327.68), 0x3A: (0.001, "g", 0), 0x3B: (0.0001, "g", 0), 0x3C: (0.1, "µs", 0),
    0x3D: (0.01, "mA", 0), 0x3E: (0.00006103516, "mm²", 0), 0x3F: (0.01, "L", 0), 0x40: (1, "ppm", 0),
    0x41: (0.01, "µA", 0),
    0x81: (1, "", 0), 0x82: (0.1, "", 0), 0x83: (0.01, "", 0), 0x84: (0.001, "", 0),
    0x85: (0.0000305, "", 0), 0x86: (0.000305, "", 0), 0x87: (1, "ppm", 0), 0x8A: (0.122, "mV", 0),
    0x8B: (0.001, "V", 0), 0x8C: (0.01, "V", 0), 0x8D: (0.00390625, "mA", 0), 0x8E: (0.001, "A", 0),
    0x90: (1, "ms", 0), 0x96: (0.1, "°C", 0), 0x99: (0.1, "kPa", 0), 0x9C: (0.01, "°", 0),
    0x9D: (0.5, "°", 0), 0xA8: (1, "g/s", 0), 0xA9: (0.25, "Pa/s", 0), 0xAD: (0.01, "mg/stroke", 0),
    0xAE: (0.1, "mg/stroke", 0), 0xAF: (0.01, "%", 0), 0xB0: (0.003052, "%", 0), 0xB1: (2, "mV/s", 0),
    0xFC: (0.01, "kPa", 0), 0xFD: (0.001, "kPa", 0), 0xFE: (0.25, "inH2O", 0),
}


def _scaled(raw: int, uas: int) -> Any:
    scale, _, offset = UAS[uas]
    v = raw * scale + offset
    return int(v) if isinstance(v, float) and v.is_integer() and scale >= 1 else round(v, 6)


def parse_mode06(pdu: bytes) -> List[Dict[str, Any]]:
    """Mode 06 answer on CAN: [46] then 9-byte records [MID][TID][UASID][value][min][max]
    (16-bit each; the MID repeats in every record, as a 2018 Corvette showed). Each test:
    {"mid", "monitor", "tid", "test", "value", "min", "max", "unit", "passed"}; values raw hex
    when the unit and scaling ID is unknown (passed is then still set, from the raw numbers)."""
    if len(pdu) < 2 or pdu[0] != 0x46:
        return []
    out = []
    for i in range(1, len(pdu) - 8, 9):
        mid, tid, uas = pdu[i], pdu[i + 1], pdu[i + 2]
        fmt = ">h" if uas & 0x80 else ">H"
        val, lo, hi = (struct.unpack(fmt, pdu[i + 3 + k:i + 5 + k])[0] for k in (0, 2, 4))
        t = {"mid": f"{mid:02X}", "monitor": MIDS.get(mid, f"monitor {mid:02X}"), "tid": f"{tid:02X}",
             "test": TIDS.get(tid, f"manufacturer test {tid:02X}" if tid >= 0x80 else f"test {tid:02X}"),
             "passed": lo <= val <= hi}
        if uas in UAS:
            t.update(value=_scaled(val, uas), min=_scaled(lo, uas), max=_scaled(hi, uas), unit=UAS[uas][1])
        else:
            t.update(value=f"0x{val & 0xFFFF:04X}", min=f"0x{lo & 0xFFFF:04X}", max=f"0x{hi & 0xFFFF:04X}",
                     unit="", scaling=f"{uas:02X}")
        out.append(t)
    return out


# -- O2 sensor test results (mode 05; not used on CAN, where they are in mode 06) ---------------

MODE05_SCALE = {0x01: (0.005, "V"), 0x02: (0.005, "V"), 0x03: (0.005, "V"), 0x04: (0.005, "V"),
                0x05: (0.004, "s"), 0x06: (0.004, "s"), 0x07: (0.005, "V"), 0x08: (0.005, "V"),
                0x09: (0.04, "s"), 0x0A: (0.04, "s")}


def o2_sensor_name(o2s: int, four_banks: bool = False) -> str:
    """Mode 05 sensor number (1-8) as bank / sensor, from the layout PID 13 or 1D describes."""
    n = o2s - 1
    if four_banks:
        return f"oxygen sensor, bank {n // 2 + 1} sensor {n % 2 + 1}"
    return f"oxygen sensor, bank {n // 4 + 1} sensor {n % 4 + 1}"


def parse_mode05(pdu: bytes, four_banks: bool = False) -> Optional[Dict[str, Any]]:
    """Mode 05 answer: [45][TID][O2 sensor][value]([min][max]). One test, like parse_mode06."""
    if len(pdu) < 4 or pdu[0] != 0x45:
        return None
    tid, o2s, val = pdu[1], pdu[2], pdu[3]
    scale, unit = MODE05_SCALE.get(tid, (1, ""))
    t: Dict[str, Any] = {"mid": f"{o2s:02X}", "monitor": o2_sensor_name(o2s, four_banks), "tid": f"{tid:02X}",
                         "test": TIDS.get(tid, f"manufacturer test {tid:02X}" if tid >= 0x80 else f"test {tid:02X}"),
                         "value": round(val * scale, 3), "min": None, "max": None, "unit": unit, "passed": None}
    if len(pdu) >= 6:
        t.update(min=round(pdu[4] * scale, 3), max=round(pdu[5] * scale, 3), passed=pdu[4] <= val <= pdu[5])
    return t


# -- vehicle information (mode 09, CAN format: [49][PID][number of data items][data]) -----------

IPT_SPARK = ("catalyst, bank 1", "catalyst, bank 2", "oxygen sensor, bank 1", "oxygen sensor, bank 2",
             "EGR / VVT", "secondary air", "evaporative system", "secondary oxygen sensor, bank 1",
             "secondary oxygen sensor, bank 2")
IPT_DIESEL = ("NMHC catalyst", "NOx catalyst", "NOx adsorber", "particulate filter", "exhaust gas sensor",
              "EGR / VVT", "boost pressure", "fuel system")


def _ascii(b: bytes) -> str:
    return bytes(c for c in b if 0x20 <= c <= 0x7E).decode("ascii").strip()


def parse_mode09(pid: int, pdu: bytes) -> Optional[Any]:
    """Calibration IDs (04), verification numbers (06), ECU name (0A): lists of strings.
    In-use performance tracking (08 spark, 0B diesel): {"drive cycles", "ignition cycles",
    "monitors": [{"name", "completed", "conditions met"}]}."""
    if len(pdu) < 3 or pdu[0] != 0x49 or pdu[1] != pid:
        return None
    body = pdu[3:]
    if pid == 0x04:
        return [s for s in (_ascii(body[i:i + 16]) for i in range(0, len(body), 16)) if s]
    if pid == 0x06:
        return [body[i:i + 4].hex().upper() for i in range(0, len(body) - 3, 4)]
    if pid == 0x0A:   # 20 bytes each: a 4-byte acronym, '-', a 15-byte name, padded with zero bytes
        names = []
        for i in range(0, len(body), 20):
            seg = body[i:i + 20]
            name = f"{_ascii(seg[:4])}-{_ascii(seg[5:])}" if len(seg) > 5 and seg[4] == 0x2D else _ascii(seg)
            if name.strip("-"):
                names.append(name)
        return names
    if pid in (0x08, 0x0B):
        counts = [_u16(body, i) for i in range(0, len(body) - 1, 2)]
        if len(counts) < 2:
            return None
        names = IPT_SPARK if pid == 0x08 else IPT_DIESEL
        mons = [{"name": n, "completed": counts[2 + 2 * k], "conditions met": counts[3 + 2 * k]}
                for k, n in enumerate(names) if 3 + 2 * k < len(counts)]
        return {"drive cycles": counts[0], "ignition cycles": counts[1], "monitors": mons}
    return None
