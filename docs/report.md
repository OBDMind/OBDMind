# The report (UI)

```
obdmind --link mx:auto report
```

reads the vehicle and writes one self-contained HTML page, then opens it in the browser: every
module that answered, with its address and code count, and under each module its codes with
their description (**n/a** when no table knows the code) and state (stored, active, pending).
Modules that did not answer are listed too. No AI, no server, no internet needed (except the
optional online VIN decoder, see `--offline`).

Nothing needs choosing in advance: the vehicle is identified from its VIN, a matching profile is
used when there is exactly one, and otherwise every address the make uses is scanned (slower,
and it also writes a capture and a draft profile, like `obdmind scan`). A read with a profile
saves a capture too (`my-data/captures/<profile>-read-<time>.json` in the OBDMind folder, VIN hidden), so a later
read can be compared with it.

| Option | |
|---|---|
| `--from <capture.json>` | report from a saved capture (a scan or a profile read), no vehicle needed (codes are described with today's tables, and a profile read's modules are named from today's profile) |
| `--scan` | scan every address even when a profile matches |
| `--out <file>` | where to write it (default `<vehicle>-<time>.html` in `my-data/reports/`; see [Where files go](getting-started.md#where-files-go)) |
| `--no-open` | do not open the browser |
| `--keep-vin` | show the full VIN (default: serial hidden, so the page can be shared) |

An example from a real vehicle, a 2018 Corvette read through an OBDLink MX:
[examples/report-corvette-c7.html](examples/report-corvette-c7.html)
([view it in the browser](https://obdmind.github.io/OBDMind/examples/report-corvette-c7.html)).
It was made with `--from` from the read's capture, so it shows today's module names.

Making the report only reads; it never changes the vehicle. Each report is a dated file: keep
them to compare before and after a repair.

The header names the adapter as it identifies itself: for an OBDLink, its hardware (`STDI`,
e.g. "OBDLink MX BT r2.2"), firmware (`STI`, "STN1151 v4.0.2") and the ELM327 version it
emulates (`ATI`); other adapters give only the ELM327 version. Next to it, the battery voltage
the adapter measures at the OBD port (`ATRV`), read first, before the read keeps the modules
awake: useful when the engine is off, where the engine computer's own "control module voltage"
(current data, PID 42) reads near 0 V because it measures the ignition supply. The adapter menu names Bluetooth
ports after the paired device ("OBDLink MX"), read from Windows' Bluetooth settings.

The report names the vehicle bus the adapter found. On CAN at 500 kbps (US vehicles from model
year 2008, most others from about then) it lists every module; on the older buses (J1850,
K-line) and on CAN at 250 kbps it lists the engine and emissions codes only (generic OBD-II), and
says so in a note.

## Freeze frame

After the code table, a **Freeze frame** section shows what each engine or emissions computer
recorded when it stored a code (generic OBD-II mode 02, frame 0): the code, then readings such as
engine speed, load, coolant temperature, fuel trims, vehicle speed and throttle position. It is
read on every report, profile read or scan, at the cost of a few requests. Only the PIDs the ECU
says it supports (its mode 02 bitmaps) and OBDMind can decode (`PIDS` in `protocols/j1979.py`)
are asked for. Values follow the units setting (the window's Settings, or `--units`; default US: °F, mph, psi).

When no ECU holds one, the section says "No freeze frame is stored" (normal when no emissions code
is stored, and after codes are cleared). A report made from a capture
older than this feature says the freeze frame was not read. Manufacturer snapshots (UDS `19 04`)
are not shown yet; `obdmind scan --deep` keeps them as hex in the capture.

## Other generic OBD-II sections

Below the freeze frame come the other standard (SAE J1979) reads a scan tool offers. They are
read on every report too, and each says so when the vehicle has nothing to show or when it was
not read (a capture older than these sections).

| Section | Mode | What it shows |
|---|---|---|
| Readiness monitors | 01, PIDs 01 and 41 | per ECU: check-engine light, code count, and for each supported self-test (catalyst, EVAP, O2 sensor, EGR, ...) whether it completed since codes were cleared and in this drive cycle; a line naming those not complete, and the usual US inspection rule |
| On-board monitor tests | 06 (CAN only) | every test result with its limits and pass / fail: O2 sensors, catalyst, EVAP, EGR, misfire counts per cylinder; tests 80 and up are the manufacturer's own and unnamed |
| Oxygen sensor tests | 05 (older buses only) | O2 sensor results on J1850 and K-line vehicles; on CAN they are part of mode 06 and the section says so |
| Current data | 01 | one reading of every PID the ECUs support and OBDMind decodes; PIDs supported but not decoded are listed by number |
| Vehicle information | 09 | ECU name, calibration IDs and verification numbers, in-use performance (how often each monitor completed against the drives where it could run) |
| Sensors you can record | 01 | the last section: every supported sensor by the name `obdmind log` takes, the basic set marked, with a ready command (see [Recording sensors](logging.md)) |

Mode 06 limits are the manufacturer's: a "fail" means the ECU's own test is outside its own
limits, the same judgement that sets a code once confirmed. Values follow the units setting.

The decoding tables (PIDs, monitor and test IDs, units and scaling) are in
`src/obdmind/protocols/j1979.py`, written from the public SAE J1979 definitions; the requests are
in `Obd2.report_data()` (`protocols/obd2.py`). The same data is in `scan_dtcs` output
(`modules["generic OBD-II"]["obd_data"]`) and in scan captures (`generic.obd_data`).

## Code layout: adding another UI

```
src/obdmind/ui/
  model.py       ReadView: vehicle, modules, codes, freeze frames, generic OBD-II data; built from a code read or a scan capture
  report/        this UI: report.html (template) and its renderer
```

`api.Session.read_view()` does the reading for any UI and returns a `ReadView`. A new UI (for
example a live page with Connect and Read buttons, served by `obdmind ui` on localhost) is a new
package next to `report/` that calls `read_view()` and displays the result; it can reuse
`report.html`.
