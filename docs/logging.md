# Recording sensors (data log)

```
obdmind --link mx:auto log                                 # the basic set, until Ctrl+C
obdmind --link mx:auto log rpm,speed,coolant --for 10m     # chosen sensors, for 10 minutes
obdmind --link mx:auto log --list                          # what this vehicle supports
```

`obdmind log` reads the chosen sensors over and over and writes one row per reading to a CSV file,
with a time stamp, for a set time or until Ctrl+C. Nothing is shown live: one status line counts the
rows. In [the OBDMind window](ui.md) it is **Record sensors**. It only reads (generic OBD-II mode 01),
so it needs no plan and never changes the vehicle.

| Option | |
|---|---|
| `<sensors>` | comma list of names or PID numbers, e.g. `rpm,speed,coolant` or `0C,5C`. None: the basic set. `all`: every supported sensor |
| `--for <time>` | how long: `90s`, `10m`, `1h` (none: until Ctrl+C) |
| `--every <time>` | time between rows, e.g. `1s` for long recordings with small files (none: as fast as the vehicle answers) |
| `--list` | list the sensors this vehicle supports, then stop |
| `--out <file>` | CSV file (default: `my-data/logs/<vehicle>-<time>.csv`) |

The HTML report's last section, **Sensors you can record**, lists the same sensors for the vehicle
it read, with the names to type.

## The file

```
time,elapsed_s,rpm,speed (mph),coolant (°F),load (%),throttle (%),...
2026-12-05 10:31:02.114,0.000,812,0,183.2,21.6,14.9,...
2026-12-05 10:31:02.731,0.617,815,0,183.2,21.2,14.9,...
```

- `time`: the computer's local time with milliseconds; `elapsed_s`: seconds since the start
  (easiest for charts).
- One column per sensor, its unit in the header; units follow the units setting (the window's Settings, or `--units`; default US: mph, °F,
  psi, miles).
- An empty cell: that sensor did not answer in that row. The recording goes on.
- Each row is written as soon as it is read: stopping with Ctrl+C (or a dead battery) keeps
  everything recorded so far.
- It opens in Excel, LibreOffice or Google Sheets (UTF-8 with a byte-order mark, so `°` shows
  correctly in Excel).
- No VIN in the file; the vehicle's name is in the file name.

The recording stops by itself when the time is up, or when the vehicle has not answered for 10
rows in a row (ignition turned off).

## The basic set

Supported on nearly every OBD-II vehicle. Each is recorded only where the vehicle says it supports
it (most vehicles have a mass air flow sensor or a manifold pressure sensor, not both).

| Name | Sensor | PID |
|---|---|---|
| `rpm` | engine speed | 0C |
| `speed` | vehicle speed | 0D |
| `coolant` | coolant temperature | 05 |
| `intake_temp` | intake air temperature | 0F |
| `load` | calculated engine load | 04 |
| `throttle` | throttle position | 11 |
| `maf` | mass air flow | 10 |
| `map` | intake manifold pressure | 0B |
| `stft1`, `ltft1` | short-term and long-term fuel trim, bank 1 | 06, 07 |
| `timing` | ignition timing advance | 0E |
| `voltage` | control module voltage | 42 |
| `fuel_level` | fuel level | 2F |
| `baro` | barometric pressure | 33 |

Every other PID OBDMind decodes can be picked by name (`oil_temp`, `fuel_rate`, `ambient_temp`,
`cat_temp_b1s1`, `o2_1_voltage`, ...) or by number; `--list` shows the names for the vehicle at
hand, and `SENSOR_NAMES` in `src/obdmind/protocols/j1979.py` has them all.

## How fast

Each request through an ELM327 adapter over Bluetooth takes roughly 50 to 100 ms. On CAN (nearly
every car from 2008 on) one request asks the engine computer for up to **6 sensors at once**, so
the basic set takes 3 requests per row: about 3 to 5 rows a second. An ECU that refuses several
at once, and the older buses (J1850, K-line), are read one sensor per request, so a row takes
longer. Each ECU is asked directly (its physical address), not every ECU at once. The simulator
(`--link sim:demo`) answers instantly; it is paced at 10 rows a second.

## Battery and adapter

With the engine off a long recording drains the battery, and the OBDLink MX does not go to sleep
while data flows. OBDMind reads the battery voltage first and warns below 12.2 V. Record with the
engine running.

## For developers: more sensors later

`src/obdmind/sensorlog.py` works on `Sensor` entries: a name, a label, a unit, and where to read it
(today a mode 01 PID and the ECU that answers it). Generic OBD-II is the first source of sensors.
Manufacturer sensors (transmission temperature, oil temperature, boost, ...) can come from
profiles later, for example:

```yaml
sensors:
  - {name: trans_temp, module: transmission, request: "22 19 40", decode: "A-40", unit: "°C"}
```

That needs a field in `profiles/schema.json`, a `Sensor` that reads a UDS identifier instead of a
PID, and the same rule as every profile: written from observation, never from manufacturer
documents. The recorder, `--list` and the report section would pick them up unchanged.

Tests: `tests/test_sensorlog.py` (the simulator answers several PIDs in one request like a CAN ECU;
`single_pid_only` makes it refuse, to test the fallback).
