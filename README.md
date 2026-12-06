# OBDMind

Open-source vehicle diagnostics for people and AI agents.

- Reads and clears trouble codes in **every module** of a vehicle, not only the engine.
- Works on cars, trucks and BMW motorcycles.
- Built to reset service reminders.
- An AI assistant can drive it through the
  [Model Context Protocol](https://modelcontextprotocol.io) (MCP): it can scan the car, read and
  explain codes and prepare changes.
- Nothing that changes the vehicle is sent until a person reviews it and types `yes`.

<img src="docs/report-example.png" width="660" alt="OBDMind trouble-code report: modules, codes, descriptions and their state">

*The report from `obdmind report` ([details](docs/report.md)), here for the simulated GMC demo
vehicle. A real one, from a 2018 Corvette:
[view it in the browser](https://obdmind.github.io/OBDMind/examples/report-corvette-c7.html)
or [download it](docs/examples/report-corvette-c7.html).*

## What it does

- **Reads codes in every module**, not just the engine.
- **Explains each code:** meaning, state (active, stored, pending).
- **Clears codes and resets service reminders**, only after you type `yes`.
- **Works on unknown vehicles:** `obdmind scan` finds the modules.
- **Shares recipes:** one tested reset serves a whole family of models.
- **Records sensors** (engine speed, temperatures, fuel trims, ...) to a CSV file with time
  stamps, for a set time: `obdmind log`.
- **Records sessions** to replay without the vehicle.

## Supported adapters

| Link | Hardware | Reaches |
|---|---|---|
| `mx:auto` | OBDLink MX (Bluetooth; finds the port). A fixed port: `mx:COM5` (your port); other ELM327 / STN adapters: `elm:COM5@38400` | generic OBD-II and CAN modules, incl. GM GMLAN and BMW D-CAN |
| `enet:auto` | BMW ENET cable (OBD socket to Ethernet) | BMW F/G-series cars and BMW motorcycles (HSFZ, DoIP) |
| `sim:demo` | none | built-in simulated vehicles, recordings of real sessions |

<p>
  <img src="docs/adapter-obdlink-mx-plus.png" height="180" alt="OBDLink MX+ Bluetooth adapter">
  &nbsp;&nbsp;
  <img src="docs/adapter-bmw-enet-cable.png" height="180" alt="BMW ENET cable">
</p>

*Left: OBDLink MX+ (tested: the original MX). Right: BMW ENET cable, for BMW motorcycles.*

## How it differs from a scan tool

- **No app:** a simple menu in a Command Prompt window, or typed commands.
- **One command reads everything:** generic OBD-II and manufacturer (enhanced) codes from every
  module, shown in an HTML report in your browser, with the standard OBD-II data a scan tool
  shows: freeze frame, readiness monitors, on-board test results, current data.
- **Clears and resets from recipes:** clearing codes or a service light runs a predefined series
  of commands from a profile file, shown to you first.
- **Optional AI assistant:** chat with any LLM (Claude, ChatGPT, ...) to run OBDMind and help
  diagnose.

## Quick start

### Install (once, Windows)

1. **Install Python** (3.10 or newer) from [python.org/downloads](https://www.python.org/downloads/).
   On the installer's first screen, tick **"Add python.exe to PATH"**.
2. **Get OBDMind**, one of two ways:
   - **Not a programmer: download the ZIP.** At the top of this page, click the green
     **Code** button (1), then **Download ZIP** (2). Right-click the downloaded ZIP, choose
     **Extract All**, and open the `OBDMind-master` folder inside.

     <img src="docs/github-download-zip.png" width="360" alt="GitHub Code button, then Download ZIP">

   - **Programmer: clone it.**
     ```
     git clone https://github.com/OBDMind/OBDMind
     cd OBDMind
     ```
     (or `pip install -e .` into your own environment, see
     [Getting started](docs/getting-started.md#install)).
3. **Double-click `install.bat`** in the OBDMind folder (or run `install` there). It sets
   everything up (a minute or two) and says when it is done. If Windows shows "Windows protected
   your PC", click **More info**, then **Run anyway**.
4. **Open a Command Prompt in that folder:** in File Explorer, click the address bar, type `cmd`
   and press Enter. Every command below is typed there.
5. **Try it without a car:** type `obdmind --link sim:demo report` and press Enter. A sample
   report opens in your browser.

   <img src="docs/command-prompt-demo.png" width="460" alt="Command Prompt in the OBDMind folder with the command obdmind --link sim:demo report">

`obdmind` works in a Command Prompt opened in the OBDMind folder. In PowerShell (Windows
Terminal's default) type `.\obdmind` instead. Linux and macOS: see
[Getting started](docs/getting-started.md#install).

### The menu (easiest)

Double-click **`obdmind.bat`** (or type `obdmind`). Pick the adapter once, then a number:

```
  1. Read trouble codes (report in your browser)
  2. Clear engine trouble codes (generic OBD-II, any vehicle)
  3. Reset the service reminder
  4. Scan an unknown vehicle (find every module)
  5. Try the demo vehicle (no adapter needed)
  6. Choose another adapter
  7. Send to the developer: a vehicle scan, or a recipe that worked
  8. Record sensors to a CSV file (engine speed, temperatures, ...)
  0. Quit
```

Clearing and resetting show exactly what will be sent and wait for you to type `yes`. The steps
below do the same with commands.

### Read trouble codes

1. **Plug the adapter** into the OBD-II port, under the dashboard on the driver's side.
2. **Turn the ignition on** (engine running or not). Leave it on until the read finishes.
3. **Pair the adapter** (first time only): pair the OBDLink MX over Bluetooth in Windows
   settings. `mx:auto` finds its COM port.
4. **Read the codes:**
   ```
   obdmind --link mx:auto report
   ```
   OBDMind reads the VIN, works out the vehicle and reads every module it finds. This takes about
   a minute with a known vehicle, a few minutes with an unknown one. Nothing on the car is changed.
5. **Read the report.** It opens in your browser: each module, its codes, what each code means
   (or "n/a" if not known yet) and whether it is active now or only stored. Below the codes:
   the freeze frame, readiness monitors (ready for an emissions test?), on-board test results,
   current data and the engine computer's identification. The file stays in `my-data/reports/`.

Tip: leave out `--link` (just `obdmind report`) and OBDMind lists the adapters it finds (an
OBDLink paired over Bluetooth, a BMW ENET cable with a vehicle on it, other COM ports) and asks
which one to use:

```
Which adapter?
  1. BMW ENET cable: vehicle at 169.254.241.220 (HSFZ, VIN ...xxxxxx)
  2. COM12: OBDLink (OBD Solutions) adapter over Bluetooth
  3. simulated demo car (no adapter needed)
Number:
```

If you always use the same adapter, save it in the `OBDMIND_LINK` environment variable and the
question is skipped. In the Command Prompt:

```
setx OBDMIND_LINK mx:auto
```

Then close the Command Prompt and open a new one: `setx` saves it for good, but only new windows
see it. (`set OBDMIND_LINK=mx:auto` instead lasts until this window closes.) To get the question
back, e.g. when you switch between adapters, clear it: `setx OBDMIND_LINK ""`.

Distances are shown in miles. For kilometres, add `--units metric` to a command, or save it the
same way: `setx OBDMIND_UNITS metric`.

### Clear trouble codes

Fix the cause first: a code that comes back after clearing points to a real fault.

1. Adapter plugged in, **ignition on, engine off**.
2. **Make a plan** (nothing is sent yet):
   ```
   obdmind --link mx:auto identify               # shows the matching profile, e.g. bmw-z4-e89
   obdmind --profile bmw-z4-e89 clear             # every module the profile knows
   obdmind clear                                  # no profile: engine / emissions codes only
   ```
3. **Run it:**
   ```
   obdmind --link mx:auto plan run
   ```
   It lists every request it will send; type `yes` to send them (anything else cancels).
4. **Check:** run `obdmind --link mx:auto report` again; the codes should be gone.

Clearing also resets the emissions readiness monitors: the car needs some driving before an
emissions test will pass.

### Reset a service reminder

Experimental: no reset recipe has been confirmed on a vehicle yet, and only profiles with a
`service` section support it (`obdmind profiles` lists them).

1. Adapter plugged in, **ignition on, engine off**.
2. **See the current state:** `obdmind --link mx:auto --profile <id> service status`
3. **Make a plan:** `obdmind --profile <id> service plan`, plus the profile's values, e.g.
   `date=2027-06-01 km=10000`
4. **Run it:** `obdmind --link mx:auto plan run`, review, type `yes`.
5. **Check:** `service status` again, or the reminder on the dashboard.

### All commands

```
obdmind ports                          # find the adapter's COM port
obdmind --link mx:auto report         # read every module, open an HTML report
obdmind --link mx:auto dtc            # read codes in the terminal
obdmind --link mx:auto scan           # unknown car: find every module, write a draft profile
obdmind codes P0171                    # explain a code, no vehicle needed
obdmind clear                          # make a plan that clears codes (nothing is sent)
obdmind --link mx:auto plan run       # review the plan, type yes to send it
```

See [docs/commands.md](docs/commands.md) for the rest.

### With an AI assistant

OBDMind does not need AI, but an assistant is good at explaining codes and what to check first.
There are two ways to use one.

#### Without MCP: you run OBDMind, the assistant explains

Nothing to set up; works with any AI chat (Claude, ChatGPT, Gemini, ...).

1. Read the car as usual: `obdmind --link mx:auto report`.
2. Give the assistant the results: copy the codes from the report page into the chat, or attach
   the report file from `my-data/reports/`.
3. Ask, for example: *"My car (year, make, model) shows these trouble codes. What do they mean,
   and what should I check first?"*

An assistant that can run commands on your PC (Claude Code, for one) can also run the reading
commands itself and read their output: `obdmind --link mx:auto --json dtc`.

#### With MCP: the assistant uses OBDMind itself

The assistant connects to the car, reads and explains the codes, and can prepare a clear plan
for you to run. MCP (Model Context Protocol) is the standard way AI apps use outside programs;
OBDMind's MCP server is an optional part. The AI app chooses and runs the model: OBDMind works
with any app that supports local (stdio) MCP servers.

1. **Add the MCP server** (once), in a Command Prompt in the OBDMind folder:
   ```
   install mcp                        # programmers: pip install -e ".[mcp]"
   ```
2. **Tell the AI app where OBDMind is.** Replace `C:\OBDMind` with your OBDMind folder:
   ```
   claude mcp add -s user obdmind -- C:\OBDMind\.venv\Scripts\obdmind.exe mcp     # Claude Code
   ```
   Claude Desktop: add to its config file (Settings, Developer, Edit Config):
   `{"mcpServers": {"obdmind": {"command": "C:\\OBDMind\\.venv\\Scripts\\obdmind.exe", "args": ["mcp"]}}}`
   (JSON needs each `\` doubled).
   Other apps: the same command (`...\.venv\Scripts\obdmind.exe`) and argument (`mcp`) in their
   MCP settings.
3. **Start a new session** in the AI app and ask, for example: *"use obdmind to connect to
   sim:demo, read all trouble codes and explain them"* (no car needed), or with the adapter
   plugged in: *"connect to mx:auto and read all trouble codes"*.

Only one program can use the adapter at a time: close any `obdmind` command in a Command Prompt
first. Clearing codes stays with you: the assistant can make the plan, you run
`obdmind --link mx:auto plan run` and type `yes`.

## Help improve OBDMind

Three files help, each one zip in `my-data/to-send/` to email to endurodave.dev@gmail.com
(nothing is sent automatically, the VIN serial is hidden, and each zip lists what it holds):

- a **crash report**, saved automatically if OBDMind fails;
- a **vehicle scan** (menu 7, or `obdmind share vehicle`), so your vehicle's modules get names;
- a **recipe that worked** (menu 7, or `obdmind share recipe`): a code clear or service reset you
  got working on your vehicle, so other owners get it too.

See [Sending files to the developer](docs/send-to-developer.md).

## Questions and answers

**Which vehicles work?**
Any OBD-II vehicle the OBDLink MX can talk to. The adapter finds the vehicle's bus itself, and
the report shows which one it found:
- **CAN at 500 kbps** (ISO 15765-4, 11-bit or 29-bit identifiers; in the US nearly every car and
  light truck from model year 2008, in Europe most from about the same time): trouble codes in
  every module.
- **Older buses** (SAE J1850 PWM and VPW, ISO 9141-2, ISO 14230 KWP2000 on K-line) and CAN at
  250 kbps: the engine and emissions codes (generic OBD-II). Other modules on these buses are not
  reached yet.

Motorcycles (BMW Motorrad) and the BMW ENET cable are in progress.

**Which adapter do I need?**
Tested: OBDLink MX. Should work, untested: OBDLink MX+, LX and other ELM327 / STN adapters.
BMW motorcycles: BMW ENET cable.

**Can it damage my car?**
Reading is read-only: the safety gate lets only read requests through. Clearing codes or
resetting a reminder is sent only after you see the exact requests and type `yes`. Every change
is logged.

**A module says "no response". Is it broken?**
Usually not. It may be asleep, need the ignition on, or not be on the diagnostic connector at
all. Try again with the ignition on.

**What does "n/a" mean in the report?**
OBDMind has no description of that code yet. The code itself was read correctly; look it up in
the service manual or online, and record what you found with `obdmind codes <code> --make <make>
--add "<meaning>"`.

**I cleared a code and it came back.**
The fault is still there: clearing only erases the record. Fix the cause, then clear again.

**Does it need the internet?**
Only to install, and to decode the VIN (year, model, engine) with the US government's free
decoder (NHTSA vPIC). Without internet, or with `--offline`, the VIN is decoded from its own
characters and everything else works the same.

**Is my data sent anywhere?**
Only the VIN, to NHTSA vPIC, for decoding (`--offline` turns that off). Reports and scans stay
on your PC; reports hide the VIN's serial number unless you ask for it with `--keep-vin`.

**What is the MCP server?**
An optional part that lets an AI assistant use OBDMind. MCP (Model Context Protocol) is a
standard way for AI apps to call outside programs as tools. `obdmind mcp` offers tools such as
*identify the car*, *read codes*, *explain codes* and *make a clear plan*; the assistant calls
them and gets structured results back.

**Do I need an AI assistant or the MCP server?**
No. Every command and the report work on their own, offline, with no AI.

**Which AI assistants work with it?**
Any that support MCP, such as Claude Desktop and Claude Code (see
[AI agents](docs/ai-agents.md)).

**Can the AI change something on my car?**
No. The MCP server can make a plan but has no tool that runs one, and `obdmind plan run` only
accepts a `yes` typed by a person in a Command Prompt or terminal window: an answer piped in by
a script or an AI tool is refused.

**Why not let the AI run `obdmind` commands directly?**
An assistant with a terminal (Claude Code) can, for reading. MCP still matters: most AI apps have
no terminal, the MCP server keeps one connection to the adapter for the whole conversation, and
it is a hard boundary: no tool that changes the car exists there.

**Does it work on Linux or macOS?**
It is Python, so it should: install it by hand ([Getting started](docs/getting-started.md#install))
and use the adapter's serial port. It has been tested on Windows only.

**Is it free?**
Yes. The code is MIT licensed, the vehicle profiles and code tables are public domain (CC0).

## Documentation

| | |
|---|---|
| [Getting started](docs/getting-started.md) | install, connect an adapter, first scan, record and replay |
| [Commands](docs/commands.md) | every `obdmind` command and option |
| [The report (UI)](docs/report.md) | the HTML report of modules and codes; adding another UI |
| [Trouble codes](docs/codes.md) | what a code means, its state, description tables, recording what you found |
| [Safety and plans](docs/safety.md) | the safety gate, plans, the audit log |
| [AI agents (MCP)](docs/ai-agents.md) | setting up the MCP server, its tools, what an agent can and cannot do |
| [Vehicle profiles](docs/profiles.md) | which vehicles have a profile, and their tested recipes |
| [Adapters and protocols](docs/adapters.md) | MX, ELM327, ENET, simulator; addressing and scan ranges |
| [Vehicle profiles](docs/profiles.md) | the profile format, generated and curated profiles |
| [Developer guide](docs/developer.md) | for developers (and their AI assistants): vocabulary, layers, common tasks, testing without a car |
| [Architecture](docs/architecture.md) | layers, source map, design choices |
| [Vehicle notes](docs/vehicle-notes.md) | what was learned on real vehicles |
| [Recording sensors](docs/logging.md) | `obdmind log`: chosen sensors to a CSV file with time stamps; the basic set; how fast |
| [Sending files to the developer](docs/send-to-developer.md) | crash reports, vehicle scans and recipes that worked: what each zip holds, how to make it, where to send it |
| [Data and licensing](docs/licensing.md) | MIT code, CC0 profiles, manufacturer data stays private |
| [Roadmap](docs/roadmap.md) | what comes next |

AI agents working on this repository: start with [CLAUDE.md](CLAUDE.md) or [llms.txt](llms.txt).

## Development

See the [Developer guide](docs/developer.md).

```
python -m venv .venv && .venv/Scripts/pip install -e ".[dev]"     # Windows; .venv/bin/pip elsewhere
.venv/Scripts/python -m pytest
.venv/Scripts/obdmind profiles --check
```

## Safety

OBDMind can write to vehicle computers, and a wrong write can disable a module. Reads pass
freely; anything else is refused unless it is an exact request of a plan a person approved by
typing `yes` in an interactive window. The MCP server has no tool that sends a change. See [Safety and plans](docs/safety.md).

Use at your own risk. OBDMind is not affiliated with or endorsed by any vehicle or adapter
manufacturer; names are used only to describe compatibility.

## License

Code: [MIT](LICENSE). Vehicle profiles: [CC0 1.0](profiles/LICENSE). Manufacturer data is never
committed: see [Data and licensing](docs/licensing.md).
