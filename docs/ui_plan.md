# Plan: a simple UI (`obdmind ui`)

Status: steps 1 to 3 and 8 built (see [The OBDMind window](ui.md)); installers and AI control next.
Roadmap item 7.

The command line is not friendly for most users. The UI is a window with buttons, built on the same
`api.Session` as the command line and the MCP server. The command line stays for advanced
use and AI agents.

## Decisions

- **Platforms:** Windows and macOS first, Linux too. No phone app for now.
- **Technology:** a local web page (HTML, CSS, a little JavaScript) served by OBDMind's Python,
  shown in its own window by [pywebview](https://pywebview.flowrl.com/) (BSD licence).
- **Installer:** a download that needs no Python: `setup.exe` on Windows, a `.dmg` on macOS, an
  AppImage on Linux, built by GitHub Actions at each release.
- **AI control:** through the user's existing AI app and account, over MCP. OBDMind has no chat
  box, no AI provider settings and no API keys of its own (see [AI control](#ai-control)).

## Why a local web page

- It reuses the HTML report (`ui/report/`) and `ui.model.ReadView`: the UI is that page plus
  buttons.
- It looks modern without a heavy toolkit. pywebview uses the system's own web engine: Edge
  WebView2 on Windows (built into Windows 10 and 11), WebKit on macOS, WebKitGTK or Qt on Linux.
- A phone app later could use the same page.

Frameworks considered and not chosen:

| Framework | Why not (for now) |
|---|---|
| NiceGUI | Python only and modern, but a larger dependency and no reuse of the report |
| Flet (Flutter) | good for phones, which are not a goal yet; young; Bluetooth from a phone unproven |
| PySide6 (Qt) | about 100 MB to ship, more code, no reuse of the report |
| Tkinter / CustomTkinter | dated look, awkward layouts |
| Textual | still a terminal |

## Linux

- pywebview on Linux needs GTK and WebKitGTK (`python3-gi`, `gir1.2-webkit2-4.1`) or Qt. Most
  desktops have GTK already. Where neither is available, `obdmind ui` opens the same page in the
  default browser instead (`--browser` forces this on every system).
- Adapter access: a Bluetooth adapter is bound with `rfcomm` to `/dev/rfcomm0`, and the user must be
  in the `dialout` group. The UI explains this when it finds no port it can open.
- Packaging: an AppImage at first (one file, runs on most distributions). `pipx install obdmind`
  works too. Flatpak and Snap restrict serial ports and Bluetooth, so they come later or never.

## First version

One window, four things:

1. **Adapter:** a list of ports (pyserial lists them; Bluetooth pairing is done in the system's
   settings first) and ENET. A **Connect** button, then the battery voltage and the vehicle
   (VIN decoded, profile matched).
2. **Read codes:** reads every module and shows the report inside the window. Save as HTML.
3. **Clear codes:** makes the plan, shows its exact requests, asks the person to type `yes`, runs
   it, then reads the codes again.
4. **Record sensors:** checkboxes (the basic set ticked), a duration, Start and Stop, the row count
   while it runs, then Open folder.

Later: scan an unknown vehicle, service reminder reset, send to the developer, settings (units,
default adapter), a live sensor view.

## How it fits the code

```
pywebview window  <->  local page (HTML/JS)  <->  ui/app.py (Python)  ->  api.Session  ->  GuardedLink
```

- New package `src/obdmind/ui/app/`: a small server (Python's `http.server`, or Starlette if it
  needs pushed progress), the page, and the actions. Like every UI it never calls protocols or
  links directly.
- pywebview is an optional dependency: `pip install "obdmind[ui]"`. The installers include it.
- **Long operations** (a scan takes minutes, a recording as long as asked) run in a worker thread.
  The page polls the progress (or gets it by server-sent events) and has a Cancel button.
  `ui.console.Status` gets a callback so its progress reaches the page as well as the terminal.
- One operation at a time: the adapter is a single serial line.

## Safety: confirming a change

Today `obdmind plan run` refuses anything but a person typing `yes` in a terminal. The UI needs its
own way to get that confirmation, without opening a door for AI agents or other programs:

- The confirm dialog shows the plan's exact requests and the modules they go to, and needs `yes`
  typed in.
- The server listens only on `127.0.0.1`, on a random port, and every request must carry a random
  token that is only in the page it served. Requests from other web pages are refused (the
  `Origin` header is checked).
- In the pywebview window the plan run goes through pywebview's Python-JavaScript bridge, not over
  HTTP. Only the browser fallback uses HTTP for it, with the token.
- The MCP server gets no new tool. Plans still run only through `GuardedLink`, and every run is in
  the audit log as today.
- `docs/safety.md` documents the UI's confirmation, as it does `plan run` today.

## AI control

A person can drive OBDMind with the buttons, or ask their AI to do it in plain words, typed or
spoken. The AI is the one the user already has (Claude, ChatGPT, Copilot, Gemini, a local model,
...), in its own app and on its own account. OBDMind connects to it through MCP.

### What MCP is, and what it gives

MCP (Model Context Protocol) is the open standard for an AI app to use the tools of another
program. Anthropic published it; OpenAI, Google and Microsoft support it in their AI products. It
works in this direction:

```
the user's AI app (chat, voice, the model, the user's account)  --MCP-->  OBDMind (tools)
```

OBDMind describes its tools: a name, a description, and the parameters as JSON Schema. The AI app
decides when to call them, calls them, and shows the answers in the conversation. OBDMind already
has this server (`obdmind mcp`, [AI agents](ai-agents.md)).

The other way to add AI would be **direct access**: OBDMind calls an AI provider's API itself and
has its own chat box. Compared:

| | MCP (chosen) | Direct access to an AI provider |
|---|---|---|
| Chat, voice, model | the user's AI app | OBDMind would build them |
| Account and cost | the user's existing subscription | an API key and pay-per-use, set up by the user |
| Which AI | any MCP-capable app, any model in it | the providers OBDMind codes for |
| Switch AI | any time; OBDMind does not change | a setting, if supported |
| OBDMind's work | describe tools well | provider code, prompts, chat UI, key storage |
| Control over the experience | less: the AI app decides how it talks | full |
| Setup for the user | connect OBDMind once in their AI app | paste a key |

A user's chat subscription (ChatGPT Plus, Claude Pro, ...) can't be used by another program
through the providers' APIs: those are billed separately. MCP is how "use my existing AI account"
works.

### Agent agnostic

OBDMind does not know which model calls it. The user can switch AI app, or model inside their app,
at any time, and OBDMind stays the same. How well the AI uses the tools depends on the model: good
tool descriptions and the server's instructions (`mcp_server.py`) help every model.

Support differs by AI app and changes often: desktop apps such as Claude Desktop, coding tools
(Claude Code, Cursor, VS Code), Gemini CLI and local-model apps (LM Studio) connect to local MCP
servers. Some apps (ChatGPT in particular) accept only servers on the internet; OBDMind stays on the
user's computer, so those need a later solution or are not supported. Check each app when building
the "Connect your AI" page.

### One adapter, three ways to drive it

The adapter is one serial line: only one program can open it. So when the UI runs, it owns the
adapter and everything goes through it:

```
buttons in the window      ──┐
AI app ── MCP over HTTP   ───┼──>  actions (one list)  ->  api.Session  ->  GuardedLink  ->  adapter
AI app ── obdmind mcp     ───┘     (forwards to the running UI; opens the adapter itself if no UI runs)
```

- **One list of actions** (read codes, scan, record, make a clear plan, ...) used by the buttons
  and the MCP tools alike, so they never differ.
- The UI app serves MCP over local HTTP (MCP's "streamable HTTP" transport) for AI apps that
  connect to a URL.
- `obdmind mcp` (stdio, for AI apps that start the server themselves) forwards to the running UI
  when there is one, and works alone as today when there is not.
- The window shows what the AI does: the module being read, the report filling in, a plan waiting
  for confirmation.

### Voice

Voice comes from the user's side, not from OBDMind:

- the AI app's own voice input (where its voice mode can use tools; this varies by app);
- the system's dictation into the AI app's text box: Win+H on Windows, Fn twice on macOS.

OBDMind builds no speech recognition. Not for use while driving.

### Safety

The MCP server decides what the AI can do; the AI app can't add anything:

- **Reads and plans only.** The AI can read, scan, record and **make** plans. No tool runs a plan.
  Running one stays with the person: the confirm dialog with `yes` typed, or `obdmind plan run`.
  `GuardedLink` enforces it below the tools as today.
- **Voice never confirms a change.** A misheard word, or text the AI writes, must not clear codes.
- **Other content in the conversation.** A web page or file the AI read could contain instructions
  aimed at it (prompt injection). The worst it could do with OBDMind's tools is read the vehicle or
  write a plan nobody runs.
- **The local MCP server** listens on `127.0.0.1` only, checks the `Origin` header (so a web page
  in a browser can't reach it; the MCP specification asks for this), and needs a token the user
  copies into their AI app when connecting.
- **Data leaves the computer.** What a tool returns (codes, module names, the vehicle) goes to the
  user's AI provider. Tools hide the VIN serial number as reports do, and the "Connect your AI"
  page says what is sent.
- Many AI apps also ask the user before each tool call. That is a bonus, not something OBDMind
  relies on.

### In the UI

A **Connect your AI** page: the address and token to paste, ready-made settings for the main AI
apps with a Copy button, and for Claude Desktop, a one-click install where it is offered (it has a
packaged extension format). A small indicator shows when an AI is connected, and what it is doing.

## Installing without Python

Users download one file from the GitHub release page and install it like any other program.

| System | Build | Package | Unsigned, the user sees |
|---|---|---|---|
| Windows | PyInstaller: Python and OBDMind in one folder | [Inno Setup](https://jrsoftware.org/isinfo.php) `setup.exe`: Start menu shortcut, uninstaller, no admin needed | SmartScreen "Windows protected your PC": More info, Run anyway |
| macOS | PyInstaller `.app` (Apple silicon and Intel builds) | `.dmg` (drag to Applications) | "cannot be opened": System Settings, Privacy & Security, Open Anyway |
| Linux | PyInstaller | AppImage | nothing (mark it executable) |

- **Size:** about 30 to 50 MB. The web engine is the system's own, not shipped.
- **Built in CI:** a workflow runs on a version tag (`v*`): it builds on `windows-latest`,
  `macos-latest` (Apple silicon), `macos-13` (Intel) and `ubuntu-latest`, starts each build once
  (`obdmind --version`), and attaches the files to the GitHub release. The release step stays as
  it is: PR `develop` into `master`, tag the merge commit.
- **Profiles and data:** the built-in profiles are bundled, and `my-data` is in the user's home
  folder (installed programs can't write to their own folder).
- **Updates:** at first, the app checks the GitHub releases at start (once a day, can be turned
  off) and says when a newer version exists. No automatic update.
- **pip stays:** `pip install obdmind` and `pipx install obdmind` for developers and Linux users.
  Publishing on PyPI is roadmap item 8.
- **Alternative:** [Briefcase](https://briefcase.readthedocs.io/) (BeeWare) makes an MSI, a `.dmg`
  and an AppImage from one config. PyInstaller with Inno Setup is the more proven path; try
  Briefcase if the per-system scripts get hard to maintain.

### Code signing

Unsigned installers work, but the warnings put people off, and antivirus programs sometimes flag
unsigned PyInstaller programs by mistake.

- **Windows:** a code-signing certificate. Azure Trusted Signing costs about $10 a month (check that
  an individual developer qualifies); certificates from a certificate authority cost a few hundred
  dollars a year. Signing makes the SmartScreen warning go away as the program gains reputation.
- **macOS:** an Apple Developer account ($99 a year) for a Developer ID signature and notarization.
  Without it, each new version needs Open Anyway in System Settings.
- **Plan:** ship unsigned first, with a short page of screenshots showing how to get past the
  warning. Sign once people other than the developer use it.

## Steps

1. Done: `obdmind ui` with Connect and Read codes, in pywebview with the browser fallback; tests
   for the actions using the simulator (`sim:demo`).
2. Done: Record sensors, with progress and Stop.
3. Done: Clear codes with the typed confirmation; `docs/safety.md` updated.
4. Windows installer (PyInstaller and Inno Setup) built by CI on a tag.
5. macOS `.dmg` and Linux AppImage in the same workflow.
6. Docs: a "Getting started without the command line" page with screenshots; README.
7. AI control: the actions shared with the MCP tools, MCP over local HTTP from the UI, `obdmind
   mcp` forwarding to the running UI, the Connect your AI page.
8. Done: the rest of what the old menu did: service reminder reset (a form for its values), scan
   an unknown vehicle, send to the developer; choosing which modules to clear.
9. Later: signing, the update check.

## Open questions

- Which page library, if any: plain JavaScript, or htmx for less code.
- Whether the first release with the UI also ships the installers (steps 4 and 5) or a step later.
- Signing: when, and whether the cost is worth it before there are users.
