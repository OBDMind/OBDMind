# Architecture

```
 UI (ui/: report)    CLI (obdmind)        AI agent (MCP server)
        \                 |                  /
         +---------- api.Session ----------+       one entry point for all three
                          |
         features          identify, scan, trouble codes, service status, plans
                          |
         profiles          per-vehicle data (YAML): modules, addresses, recipes
                          |
         safety gate       reads pass; changes only inside an approved plan; audit log
                          |
         protocols         OBD-II, UDS, KWP2000, GMLAN, ISO-TP, trouble codes
                          |
         links             ELM327/STN (OBDLink MX) | BMW ENET (HSFZ, DoIP) | simulator, record/replay
```

## Source map

| Path | What |
|---|---|
| `src/obdmind/links/` | `base.py` link interface and `Address`; `elm.py` OBDLink MX / ELM327; `enet.py` HSFZ, DoIP, discovery; `sim.py` simulator, recorder, replay |
| `src/obdmind/protocols/` | `obd2.py` (generic OBD-II requests), `j1979.py` (its decoding tables: PIDs and their sensor names, readiness, mode 06 / 05 / 09), `uds.py` (UDS and KWP2000), `gmlan.py`, `isotp.py`, `dtc.py` |
| `src/obdmind/safety.py` | request classification, `GuardedLink`, audit log |
| `src/obdmind/crash.py` | crash reports: recent adapter traffic (in memory), the zip written when the CLI or the window hits an unexpected exception |
| `src/obdmind/sensorlog.py` | `obdmind log`: `Sensor`, supported sensors, several PIDs per request on CAN, the CSV recorder |
| `src/obdmind/share.py` | zips for the developer in `my-data/to-send/`: vehicle scans and recipes (`obdmind share`), cleaning (VIN serial, home path, user name) |
| `src/obdmind/plans.py` | `Plan`, `Step`: make, save, load, approve, run |
| `src/obdmind/profiles.py` | profile loading, `extends`, lookup by VIN |
| `src/obdmind/validate.py` | `obdmind profiles --check` |
| `src/obdmind/codes.py`, `vin.py` | trouble-code meaning and tables; VIN decoding |
| `src/obdmind/discovery.py` | `obdmind scan`: ranges per make, probing, identification, capture, draft profile |
| `src/obdmind/features.py` | identify, modules, code read and clear plans, service status and reset plans |
| `src/obdmind/catalog/` | identifier catalogues from private manufacturer documentation |
| `src/obdmind/ui/` | `model.py` (ReadView, what every UI shows), `report/` (the HTML report), `app/` (the window, `obdmind ui`: `Api`, the page, the browser server), `console.py` (status line) |
| `src/obdmind/api.py` | `Session`: the shared entry point |
| `src/obdmind/cli.py`, `mcp_server.py` | command line, MCP server |
| `src/obdmind/paths.py` | `~/.obdmind`, profile and data folders, `my-data/` (reports, captures, recordings, to-send), environment variables |
| `src/obdmind/scenarios/` | simulated vehicles |
| `profiles/` | vehicle profiles (CC0) and `schema.json` |
| `tools/import_opendbc.py` | regenerates `profiles/<make>/opendbc/` |
| `private/` | manufacturer data, not committed |
| `tests/` | pytest: fake MX, fake ENET gateway, simulated vehicles |

## Design choices

- **Python first.** The adapter, not the computer, limits speed (an MX does a few dozen requests
  a second), and Python has the MCP SDK and serial and network libraries. The protocol layer does
  no I/O of its own, so it can be ported later if a phone app needs it.
- **One link interface.** `request(address, data, timeout)` for normal requests,
  `request_frames(...)` for raw CAN frames (MX and simulator; the ENET links have no raw frames).
  The guarded and recording wrappers pass both through.
- **Profiles are data**, with `verified` flags for what was confirmed on a real vehicle.
- **Safety in one place.** Front ends never talk to a link directly; they get a `GuardedLink`.
- **Testable without a vehicle.** Fake adapters answer like the real ones (including recorded
  quirks), and real sessions can be recorded and replayed.
