# Developer guide

For someone who writes code and uses AI coding assistants, and wants to change OBDMind: add a
vehicle, a protocol, a UI, or fix what a real car exposed. You do not need to know automotive
diagnostics already; the terms you will meet are explained as they come up.

## The ten-minute version

```
git clone https://github.com/OBDMind/OBDMind && cd OBDMind
python -m venv .venv
.venv/Scripts/pip install -e ".[dev,mcp]"      # .venv/bin/pip on Linux and macOS
.venv/Scripts/python -m pytest -q              # no adapter, no car, no network needed
.venv/Scripts/obdmind --link sim:demo report   # a simulated car, end to end
```

- **The whole stack runs without hardware.** `sim:demo`, `sim:gmc-demo` and `sim:motorrad-demo`
  are simulated vehicles (`src/obdmind/scenarios/*.yaml`); `--record session.jsonl` on a real car
  saves every exchange, and `--link sim:session.jsonl` replays it. Most work, and every test, uses
  these.
- **One rule above all:** nothing that changes a vehicle is sent without a person typing `yes`.
  Reads are free. See [Safety and plans](safety.md) before touching `safety.py`, `plans.py` or
  `mcp_server.py`.

## Vocabulary in one screen

| Term | Meaning |
|---|---|
| OBD-II | The legal minimum every car offers: emissions data and engine codes, same for all makes (SAE J1979). "Generic OBD". |
| Module, ECU | One computer in the car: engine, transmission, ABS, body, airbag... A modern car has 10 to 80. |
| CAN | The bus the modules share. Diagnostics uses 11-bit (0x7E0) or 29-bit (0x18DA10F1) identifiers at 500 kbps. |
| ISO-TP | How a message longer than one 8-byte CAN frame is split and reassembled (first frame, flow control, consecutive frames). `protocols/isotp.py`. |
| UDS, KWP2000, GMLAN | The diagnostic languages modules speak beyond OBD-II. A request is a service byte plus data: UDS `19 02 FF` = read codes, `22 F190` = read the VIN, `14 FF FF FF` = clear codes. Answers start with service + 0x40, or `7F <service> <reason>` (a "negative response", NRC). |
| DTC | Diagnostic trouble code, e.g. `P0171`. The 2-byte code, plus (UDS) a failure-type byte and a status byte saying whether it is active, stored, pending. `codes.py` explains them. |
| Adapter, link | The box in the OBD socket (OBDLink MX, an ELM327 clone, a BMW ENET cable) and the class that drives it (`links/`). |
| Profile | A YAML file describing one vehicle: its modules, their addresses and protocols, service recipes. `profiles/`. |
| Plan | A JSON file listing the exact bytes of a change. Made by `clear` or `service plan`, sent only by `plan run` after a person types `yes`. |

## How the code is layered

```
 front ends     cli.py   mcp_server.py   ui/ (report, console)        <- people and AI agents
                          |
 session        api.Session  (wraps the link in safety.GuardedLink)
                          |
 features       features.py (identify, codes, plans)  discovery.py (scan any car)
                          |
 protocols      protocols/obd2, uds, gmlan, isotp, dtc   codes.py   vin.py      <- no I/O
                          |
 links          links/elm.py (MX, ELM327)  enet.py (BMW HSFZ / DoIP)  sim.py   <- bytes on a wire
```

- **Protocols do no I/O.** They build requests and parse answers, so they test with plain bytes.
- **Links only move bytes.** `request(addr, data, timeout) -> bytes`. `Address` (`links/base.py`)
  says where a request goes: `obd` (broadcast to emissions modules), `can:7E0`, `can:18DA10F1`,
  `bmw:12`.
- **Every request passes `GuardedLink`.** Read services (`safety.READ_SERVICES`) go through;
  anything else only as an exact step of a running, approved plan.
- **UIs show a `ReadView`** (`ui/model.py`) from `Session.read_view()` and never touch protocols.
- **Profiles and vehicles stay metric.** `units.py` converts only what people see (US by default; `--units`,
  then `OBDMIND_UNITS`, then the saved setting in `~/.obdmind/settings.json`) and turns a typed `mi=` distance into `km` before a plan is built.

Full source map: [Architecture](architecture.md).

## Common tasks

**Your car is not recognised or a module is missing.**
Run `obdmind --link mx:auto --record mycar.jsonl scan`. The scan probes every address, writes a
capture (`my-data/captures/`), a recording (`my-data/recordings/`) and a draft profile
(`~/.obdmind/profiles/`). Replay the recording
while you fix the code: `--link sim:mycar.jsonl`. Do not commit the recording or capture: they
contain the VIN.

**Add or fix a vehicle profile.**
Copy `profiles/_template/vehicle.yaml`, or start from the draft a scan wrote. `profiles/schema.json`
is the format; `obdmind profiles --check` validates everything. See [Vehicle profiles](profiles.md).
Profiles are CC0 and written from observation: never from dealer-tool files.

**Add a trouble-code description.**
`profiles/generic/codes.yaml` (standard codes) or `profiles/<make>/codes.yaml`, in your own
words. `obdmind codes P0171` shows what OBDMind knows. See [Trouble codes](codes.md).

**Watch the bytes.** `--verbose` prints every adapter command and answer. `obdmind read <module>
"22 F190"` sends one read request; anything that is not a read is refused, by design.

**A real car behaves oddly.** Typical causes, all met so far: a module that goes silent for
seconds after an OBD request, answers spread over several frames that arrive slowly, codes sent
as unsolicited frames on another identifier, a vehicle that answers only on 29-bit identifiers.
Reproduce it with a fake (`tests/test_elm.py` has a scripted fake OBDLink MX), fix it, and add the
finding to [Vehicle notes](vehicle-notes.md).

**Add a UI.** A package next to `ui/report/` that gets a `ReadView` from `Session.read_view()`;
see [The report](report.md).

**Add an MCP tool.** `mcp_server.py`: a method on `Tools` plus its registration. Reads and plan
making only: an MCP tool that runs a plan must never exist.

## Working with an AI coding assistant

The repository is set up for it:

- **`CLAUDE.md`** holds the rules an agent must follow (safety, no manufacturer data, no
  personal data) and how the code fits together. **`llms.txt`** is a short index. Point your
  assistant at them first; most agents read `CLAUDE.md` on their own.
- **Let it test against the simulator.** `sim:demo` and recordings make a closed loop: the
  agent can change code, run `pytest` and `obdmind --link sim:... dtc` and see the result
  without a car.
- **On a real car, keep the agent to reads.** `scan`, `dtc`, `report`, `read` are safe to let it
  run. Changes stay yours: the agent may make a plan, you run `obdmind plan run` in your own
  terminal. `plan run` refuses input that is not an interactive terminal, so an agent cannot
  answer `yes` for you by piping it.
- **Use the MCP server for exploring a car with an assistant** (`obdmind mcp`, see
  [AI agents](ai-agents.md)): one adapter connection for the whole conversation, structured
  answers, and no tool that changes the car. A terminal-capable agent can also call the CLI
  with `--json` for machine-readable output.
- **Review what it writes about cars.** An assistant will happily invent a service-reset byte
  sequence or a code meaning. Anything that writes to a vehicle needs evidence from a real car
  (the profile marks recipes `verified: false` until then, and a family profile lists the models
  each recipe was tested on in `tested_on`), and code descriptions must be in
  our own words, not pasted from a manufacturer or commercial database.

## Tests and CI

- `pytest` must pass and `obdmind profiles --check` must be clean; CI (`.github/workflows/ci.yml`)
  runs both on Windows and Linux, Python 3.10 and 3.13.
- Tests never use the network or hardware: `tests/conftest.py` sets `OBDMIND_OFFLINE=1` and
  points `OBDMIND_HOME` and `OBDMIND_MY_DATA` at a temporary folder.
- New adapter behaviour gets a fake that reproduces it; new vehicle behaviour gets a simulator
  scenario or a test with a fake.

## Contributing

Branch, pull request, CI green, then merge. Keep out of commits: full VINs, captures,
recordings, reports, and anything from `private/` (manufacturer data lives there, gitignored).
Users who do not use GitHub send crash reports, vehicle scans and recipes as zips by email; how to
use them is in [Sending files to the developer](send-to-developer.md#using-what-people-send).
Code is MIT, profiles and code tables CC0: see [Data and licensing](licensing.md).

## Windows notes

- `install.bat` / `obdmind.bat` are for users; developers use the `.venv` directly.
- In Bash heredocs on Windows, backslash sequences inside Python strings (`\n`, `\t`) can turn
  into control characters: edit such files with an editor, then check for stray control bytes.
