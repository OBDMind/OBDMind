# Commands

```
obdmind [--link LINK] [--profile ID] [--record FILE] [--json] [--verbose] <command> ...
```

| Option | |
|---|---|
| `--link` | `mx:auto` (finds the adapter), `mx:<port>` (e.g. `mx:COM5`, `mx:/dev/rfcomm0`), `elm:<port>[@38400]`, `enet:auto`, `enet:<ip>[:doip]`, `sim:demo`, `sim:<recording.jsonl>`. Default: `$OBDMIND_LINK` |
| `--profile` | vehicle profile id (`obdmind profiles`). Usually not needed: the profile matching the VIN is picked |
| `--record` | write every exchange to a `.jsonl` file (a bare name goes to `my-data/recordings/`), replayable with `--link sim:<file>`. It keeps the full VIN: never share it |
| `--json` | JSON output (for scripts) |
| `--offline` | never contact the online VIN decoder (NHTSA vPIC); same as `OBDMIND_OFFLINE=1` |
| `--verbose` | show the adapter traffic |

No command prints this list. Buttons instead of commands: `obdmind ui`, [the OBDMind window](ui.md)
(on Windows, double-click `obdmind.bat`).

## Reading (never changes the vehicle)

| Command | What it does |
|---|---|
| `ports` | list serial ports (the MX is a Bluetooth COM port) |
| `enet-discover` | find BMW vehicles on an ENET cable |
| `identify` | read the VIN, decode it (year, model, engine) and suggest a profile |
| `vin <VIN>` | decode a VIN without a vehicle, and list the profiles that match it |
| `scan [--make M] [--deep] [--no-write] [--keep-vin]` | no profile needed: find every module, read identification and codes, write a capture and a draft profile. `--deep` also tries the GM, Chrysler and 29-bit ranges on any make |
| `modules` | find modules in the profile's address range |
| `ident <module>` | identification of one module |
| `report [--from capture.json] [--scan] [--out file] [--no-open] [--keep-vin]` | read every module and open an HTML report of modules and codes (see [The report](report.md)) |
| `dtc [--modules a,b] [--no-generic]` | read trouble codes from the profile's modules and generic OBD-II |
| `did <module> <did>` | read one UDS data identifier (`22`) |
| `read <module> "<hex>"` | send any read-only request, e.g. `read bmw:12 "18 02 FF FF"`. A module is a profile name or an address (`can:7E0`, `bmw:12`) |
| `service status` | read the service-reminder values the profile knows |
| `log [sensors] [--for 10m] [--every 1s] [--list] [--out file]` | record sensors to a CSV file with time stamps, for a set time or until Ctrl+C (see [Recording sensors](logging.md)) |
| `codes <code>... [--make M] [--module m]` | explain trouble codes without a vehicle (see [Trouble codes](codes.md)) |
| `codes <code> --make M [--module m] --add "text" [--note "..."]` | record what a code means in your own table (`~/.obdmind/profiles/<make>/codes.yaml`) |
| `profiles [id] [--make M] [--check]` | list profiles, show one, or validate all |
| `catalog list` / `catalog compare` | identifier catalogues built from private manufacturer data |

## Making changes (two steps)

| Command | What it does |
|---|---|
| `clear [--modules a,b] [--no-generic]` | make a plan that clears trouble codes. Nothing is sent |
| `service plan key=value ...` | make a service-reset plan, e.g. `service plan date=2027-06-01 km=10000`. Nothing is sent |
| `plan show <id>` | show a plan |
| `plan run [<id>]` | show the plan (default: the newest one not run yet), ask you to type `yes`, send it. The plan file keeps each step's answer |

## Sending files to the developer

Each makes one zip in `my-data/to-send/` to email; nothing is sent (see
[Sending files to the developer](send-to-developer.md)).

| Command | What it does |
|---|---|
| `share vehicle [<capture>] [--note "..."]` | the newest scan (or the capture named) and the draft profile written from it |
| `share recipe [<plan id>] [--note "..."]` | a plan that was run, each step's answer, and your own profile it came from |

A crash report is made automatically when OBDMind fails.

## Other

| Command | |
|---|---|
| `ui [--browser]` | open the OBDMind window: read, scan and clear codes, service reset, record sensors, send to the developer (see [The OBDMind window](ui.md)) |
| `mcp` | run the MCP server on stdio for AI agents (see [AI agents](ai-agents.md)) |
| `--version` | version |
