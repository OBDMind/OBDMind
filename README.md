# OBDMind

Open-source vehicle diagnostics for people and AI agents.

OBDMind reads and clears trouble codes in **every module** of a vehicle, not only the engine, and
is built to reset service reminders. An AI assistant can drive it through the
[Model Context Protocol](https://modelcontextprotocol.io) (MCP): it can scan the car, read and
explain codes and prepare changes, but nothing that changes the vehicle is sent until a person
reviews it and types `yes`.

> **Status: early development, not released yet.** Reading and clearing codes works on real cars
> through an OBDLink MX. The BMW ENET link is tested only against a simulated gateway, and no
> service-reset recipe has been confirmed on a vehicle yet.

## What it does

- **Codes in every module:** generic OBD-II plus manufacturer diagnostics: UDS (ISO 14229),
  KWP2000 (ISO 14230), GM GMLAN, BMW extended addressing.
- **Codes explained:** each code comes with its meaning (about 250 standard codes, plus make
  tables that grow from real vehicles), its state in words (active, stored, pending) and its
  failure type. You can record what a code turned out to mean.
- **Works on an unknown car:** `obdmind scan` takes the make from the VIN, finds the modules,
  reads their identification and codes, and writes a draft profile.
- **Vehicle profiles are data:** YAML files list a vehicle's modules, addresses and service
  recipes. Module maps for about 240 models from 14 makes are generated from comma.ai's opendbc.
- **Changes only with your approval:** clearing codes or resetting a reminder is first written as
  a *plan*; `obdmind plan run` shows every byte and waits for `yes`. Every change is logged.
- **Record and replay:** save a session and replay it later without the car.

## Supported adapters

| Link | Hardware | Reaches |
|---|---|---|
| `mx:COM12` | OBDLink MX (Bluetooth), other ELM327 / STN adapters (`elm:COM5@38400`) | generic OBD-II and CAN modules, incl. GM GMLAN and BMW D-CAN |
| `enet:auto` | BMW ENET cable (OBD socket to Ethernet) | BMW F/G-series cars and BMW motorcycles (HSFZ, DoIP) |
| `sim:demo` | none | built-in simulated vehicles, recordings of real sessions |

## Quick start

```
pip install -e .                       # from a checkout, Python 3.10+
obdmind --link sim:demo dtc            # try it on a simulated car

obdmind ports                          # find the adapter's COM port (pair Bluetooth first)
obdmind --link mx:COM12 scan           # unknown car: find every module, read codes
obdmind --link mx:COM12 report         # read every module, open an HTML report of the codes
obdmind --link mx:COM12 dtc            # read codes in the terminal
obdmind --link mx:COM12 clear          # make a plan that clears codes (nothing is sent)
obdmind --link mx:COM12 plan run       # review the plan, type yes to send it
```

Set `OBDMIND_LINK=mx:COM12` once to drop `--link` from every command.

### With an AI assistant

```
pip install -e ".[mcp]"
claude mcp add obdmind -- obdmind mcp                                   # Claude Code
# Claude Desktop: {"mcpServers": {"obdmind": {"command": "obdmind", "args": ["mcp"]}}}
```

Then ask, for example: *"connect to mx:COM12, scan every module and explain the codes"*.

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | install, connect an adapter, first scan, record and replay |
| [Commands](docs/commands.md) | every `obdmind` command and option |
| [The report (UI)](docs/report.md) | the HTML report of modules and codes; adding another UI |
| [Trouble codes](docs/codes.md) | what a code means, its state, description tables, recording what you found |
| [Safety and plans](docs/safety.md) | the safety gate, plans, the audit log |
| [AI agents (MCP)](docs/ai-agents.md) | setting up the MCP server, its tools, what an agent can and cannot do |
| [Adapters and protocols](docs/adapters.md) | MX, ELM327, ENET, simulator; addressing and scan ranges |
| [Vehicle profiles](docs/profiles.md) | the profile format, generated and curated profiles |
| [Architecture](docs/architecture.md) | layers, source map, design choices |
| [Vehicle notes](docs/vehicle-notes.md) | what was learned on real vehicles |
| [Data and licensing](docs/licensing.md) | MIT code, CC0 profiles, manufacturer data stays private |
| [Roadmap](docs/roadmap.md) | what comes next |

AI agents working on this repository: start with [CLAUDE.md](CLAUDE.md) or [llms.txt](llms.txt).

## Development

```
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"     # Windows; .venv/bin/pip elsewhere
.venv/Scripts/python -m pytest
.venv/Scripts/obdmind profiles --check
```

## Safety

OBDMind can write to vehicle computers, and a wrong write can disable a module. Reads pass
freely; anything else is refused unless it is an exact request of a plan a person approved. The
MCP server has no tool that sends a change. See [Safety and plans](docs/safety.md).

Use at your own risk. OBDMind is not affiliated with or endorsed by any vehicle or adapter
manufacturer; names are used only to describe compatibility.

## License

Code: [MIT](LICENSE). Vehicle profiles: [CC0 1.0](profiles/LICENSE). Manufacturer data is never
committed: see [Data and licensing](docs/licensing.md).
