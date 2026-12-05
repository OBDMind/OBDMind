# CLAUDE.md: notes for AI agents working on OBDMind

OBDMind is a Python package (`src/obdmind`, command `obdmind`) for vehicle diagnostics: read and
clear trouble codes in every module, service-reminder reset, an MCP server for AI agents. Start
with `README.md`, then `docs/architecture.md` for the source map.

## Rules that are not negotiable

- **Never send a change to a real vehicle on your own.** Anything other than a read goes
  through a plan (`obdmind clear`, `obdmind service plan`) that a person runs with
  `obdmind plan run` and confirms by typing `yes` (it refuses input that is not a terminal). Do
  not pipe or script `yes` into it, do not bypass `GuardedLink`, and do not add an MCP tool that
  runs plans.
- **Reads are fine** on a connected vehicle (`scan`, `dtc`, `read`, `did`, `ident`).
- **No manufacturer data in the repo.** Dealer-tool files, SGBD/ODX documentation and
  manufacturer trouble-code texts go only in `private/<make>/` (gitignored) or `~/.obdmind/data`.
  Profiles under `profiles/` are CC0 and must be written from observation.
- **No personal data in commits:** no full VINs, no captures, no recordings. Everything OBDMind
  writes for the user goes in `my-data/` (gitignored). Zips users email in (`my-data/to-send/`:
  crash, vehicle, recipe; `docs/send-to-developer.md`) are read for fixes and profiles, not committed.
- Commit or push only when the maintainer asks.

## Build and test

```
python -m venv .venv
.venv/Scripts/pip install -e ".[dev,mcp]"     # .venv/bin/pip on Linux and macOS
.venv/Scripts/python -m pytest -q             # must pass
.venv/Scripts/obdmind profiles --check        # must pass; CI runs both
```

Tests need no hardware and no network (`tests/conftest.py` sets `OBDMIND_OFFLINE=1`; pass a
fake `fetch` to `vin.decode` to test the online decoder): fake adapters (`tests/test_elm.py`, `tests/test_enet.py`) and simulated
vehicles (`src/obdmind/scenarios/*.yaml`). Python 3.10+.

## How the code fits together

- UIs live in `src/obdmind/ui/` and display a `ui.model.ReadView` from `Session.read_view()`;
  they never call protocols or links. The HTML report is `ui/report/`.
- Front ends (`cli.py`, `mcp_server.py`, `ui/`) use `api.Session`, which wraps the link in
  `safety.GuardedLink`. Features live in `features.py` and `discovery.py`.
- A link implements `request(addr, data, timeout)`, and `request_frames(addr, data, listen,
  timeout)` where the transport allows raw frames (`ElmLink`, `SimLink`; the base class raises
  `LinkError`, as for the ENET links `HsfzLink` / `DoipLink`). The wrappers `GuardedLink` and
  `RecordingLink` must pass every link method through: a new method goes in all of them.
- Read-only service bytes are listed in `safety.READ_SERVICES`. Adding one widens what an AI
  agent can send without a plan: only add services that cannot change the vehicle.
- Protocols (`protocols/`) do no I/O; they build requests and parse answers.
- Trouble-code meaning: `codes.py` (structure, state, tables). Code tables are
  `profiles/generic/codes.yaml` and `profiles/<make>/codes.yaml` (`profiles/codes.schema.json`),
  written in our own words: never import texts from manufacturer or commercial code databases.
- Profiles: `profiles/schema.json` is the format. Unknown fields fail validation unless they
  start with `x-`. Generated profiles (`profiles/<make>/opendbc/`) are rewritten by
  `tools/import_opendbc.py`: never edit them by hand.

## Adapter facts worth knowing

- The OBDLink MX used in development reports ELM327 v1.3a and has no `ATCEA`; extended
  addressing is done in software in `elm.py` (`_request_ext_raw`). Keep the fake adapters in
  `tests/test_elm.py` in line with real behaviour.
- Never send an empty line to the adapter: an ELM327 repeats its last command (which could be a
  clear). Interrupt with a space. After raw-frame reads (`ATCF`/`ATCM`) restore filtering with
  `ATAR`, not a plain `ATCRA` (the MX then passes every bus frame).
- The MX's power save (`STSLCS`): sleeps after 600 s without data from the PC, or below 13.0 V
  for 3 h; wakes on data or a 0.2 V jump. `ATRV` reads the battery voltage at the OBD port.
- Real-vehicle quirks (BMW transmission silent after OBD requests, GMLAN codes as 0x5xx frames,
  VW status masks) are in `docs/vehicle-notes.md`; fix them in code, add a test that reproduces
  them with a fake.

## Style

- Plain, short docstrings and comments; explain why, not what.
- Docs in `docs/`, one topic per file; update them with the code.
- On Windows shells, write files with backslashes or `\x` escapes through an editor tool, not a
  heredoc; scan for stray control bytes afterwards.
