# Getting started

## Install

Python 3.10 or newer.

**Windows, the easy way:** download the ZIP (or clone), double-click `install.bat`, then type
`obdmind ...` in a Command Prompt opened in that folder (`.\obdmind ...` in PowerShell).
`install.bat` makes the `.venv` below; `obdmind.bat` runs the program from it: double-clicked
(or typed alone) it opens [the window](ui.md), with a command it runs that command. `.[ui]` adds the window (pywebview); plain `.`
is enough for the command line.

**By hand** (any system):

```
git clone https://github.com/OBDMind/OBDMind
cd OBDMind
python -m venv .venv
.venv/Scripts/pip install -e ".[ui]"    # Windows; .venv/bin/pip on Linux and macOS
.venv/Scripts/pip install -e ".[mcp]"   # optional: the MCP server for AI agents
```

## Try it without a car

The simulator has built-in vehicles:

```
obdmind --link sim:demo identify        # VIN, matching profile
obdmind --link sim:demo dtc             # codes from several modules
obdmind --link sim:gmc-demo scan        # scan an unknown (GM) car
obdmind --link sim:motorrad-demo --profile bmw-motorrad-r1250gs service status
```

## Connect an adapter

**OBDLink MX (Bluetooth):** pair it in the operating system (PIN 1234 if asked), plug it into
the vehicle's OBD socket and switch the ignition on (engine running is fine too). `mx:auto` reads
this computer's port list (Windows, macOS, Linux), asks each likely port (Bluetooth, or named OBD /
ELM / STN) "who are you?" and uses the one where an adapter answers. Plain USB serial devices
(development boards, GPS) are never touched: give such an adapter's port yourself, e.g. `mx:COM5`
(`obdmind ports` lists them).

```
obdmind --link mx:auto identify
```

Other ELM327 / STN adapters: `elm:COM5`, or `elm:COM5@38400` for a fixed baud rate.

**BMW ENET cable:** connect it to an Ethernet port (a USB Ethernet adapter works), switch off VPNs,
switch the ignition on, then `obdmind enet-discover`, and use `--link enet:auto`.

Without `--link`, OBDMind lists the adapters it finds and asks which one to use (only in a
Command Prompt; scripts and AI tools must give `--link`). To skip the question, set the
environment variable `OBDMIND_LINK`, e.g. `OBDMIND_LINK=mx:auto`.

Values are shown in US units (miles, mph, °F, psi). For metric: choose it in the window's
**Settings** (saved in `~/.obdmind/settings.json`, used by every command too), or `--units metric`
for one command, or `OBDMIND_UNITS=metric` (which wins over the setting). Vehicles store metric values, so only the display changes; a service-reset distance
can be given as `mi=6000` (converted to km and rounded to a whole 1,000 km, so 10,000 km) or `km=10000`.

## First scan

```
obdmind --link mx:auto scan
```

The scan needs no profile. It reads the VIN, takes the make from it, probes the address ranges
that make uses, and for every module that answers reads its identification and trouble codes.
It also decodes the VIN (see below). It writes:

- a capture: `my-data/captures/<make>-scan-<vin>-<time>.json` in the OBDMind folder (the VIN's serial part is
  hidden unless `--keep-vin`);
- a draft profile: `~/.obdmind/profiles/<make>/`, used automatically next time (unless a shipped
  profile already matches the VIN).

Scanning only reads. It takes from a few seconds to a few minutes, depending on the make and
the adapter.

## VIN decoding

`identify` and `scan` decode the VIN: the model year and make offline, and the model, trim,
engine and body through NHTSA vPIC, the US government's free VIN decoder. vPIC knows vehicles
sold in the US best. Only the VIN is sent, and results are cached in `~/.obdmind/vin-cache.json`.
Use `--offline` (or `OBDMIND_OFFLINE=1`) to never contact it.

```
obdmind vin 1G1YB2D70J5100000          # no vehicle needed
```

## The report

```
obdmind --link mx:auto report
```

reads every module and opens an HTML page of the modules and their codes. See
[The report](report.md).

## Read and clear codes

```
obdmind --link mx:auto dtc                     # all modules of the matching profile + generic OBD-II
obdmind --link mx:auto dtc --modules dme       # one module
obdmind --link mx:auto clear --modules dme     # make a plan; nothing is sent
obdmind --link mx:auto plan run                # review it, type yes
```

Clearing the generic OBD-II codes also resets the emissions readiness monitors, which some
inspections check. Re-read the codes afterwards: a code that comes back points to a real fault.

See [Safety and plans](safety.md) for how plans work.

## Record and replay

```
obdmind --link mx:auto --record z4.jsonl dtc     # save every exchange
obdmind --link sim:z4.jsonl dtc                   # replay it without the car
```

A name without a folder goes to `my-data/recordings/`, and `sim:<name>` finds it there.
Recordings are useful for writing tests. They contain the full VIN: never share them (a crash
report or a vehicle contribution in `my-data/to-send/` is the cleaned version to send).

## Where files go

What OBDMind writes for you is in one folder, `my-data/`: in the OBDMind folder when running from
it, `~/.obdmind/my-data/` for an installed copy.

| Path | What |
|---|---|
| `my-data/reports/` | HTML reports |
| `my-data/captures/` | scan and read results (VIN serial hidden) |
| `my-data/logs/` | sensor recordings (`obdmind log`, CSV) |
| `my-data/recordings/` | `--record` files (full VIN: never shared) |
| `my-data/to-send/` | zips made to be emailed to the developer: crash reports, vehicle scans, recipes ([Sending files to the developer](send-to-developer.md)) |
| `~/.obdmind/profiles/` | your own and drafted profiles (override shipped ones with the same id) |
| `~/.obdmind/plans/` | plans |
| `~/.obdmind/audit.jsonl` | every change sent and every refused request |

`OBDMIND_MY_DATA` moves `my-data/`; `OBDMIND_HOME` moves `~/.obdmind`; `OBDMIND_PROFILES` and
`OBDMIND_DATA` add profile and manufacturer-data folders.
