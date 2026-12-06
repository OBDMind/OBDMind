# Safety and plans

OBDMind can write to vehicle computers. A wrong write can disable a module or leave a vehicle
undrivable, so changes follow one path only.

## The safety gate

Every request, from any front end, passes through `GuardedLink` (`src/obdmind/safety.py`).

**Read-only requests pass:**

| Service | |
|---|---|
| OBD-II modes `01`, `02`, `03`, `05`, `06`, `07`, `09`, `0A` | live data, freeze frame, codes, tests, vehicle info |
| UDS `19`, `22`, `3E` | read codes, read data by identifier, tester present |
| KWP2000 `12`, `17`, `18`, `1A`, `21` | freeze frame, code status, read codes, identification, read local data |
| GMLAN `A9` | read codes |

**Everything else is refused** (clearing codes, OBD mode `04`, writes, routines, session or
security changes, resets, unknown services) unless it is one of the exact requests, byte for
byte and to the same module, of a plan that is running.

## Plans

A plan is a JSON file in `~/.obdmind/plans/` that lists every request it will send:

```
Plan 834d6d38: Clear trouble codes
  vehicle: BMW Z4 E89 (2009-2016)
  recipe tested on this model: yes
  1. [CHANGE] bmw:12   14 FF FF        clear fault memory of dme
```

1. **Make:** `obdmind clear`, `obdmind service plan`, or an AI agent through MCP. Nothing is sent.
2. **Review and run:** `obdmind plan run` shows the plan and asks
   *"Send this change to the vehicle? Type yes"*. Only `yes` sends it, and only when it is typed
   in an interactive window: if the input is not a terminal (piped in by a script or an AI tool,
   e.g. `echo yes | obdmind plan run`, or closed) nothing is sent. This raises the bar; a program
   that fakes a terminal could still get past it, which is why the MCP server has no tool that runs
   plans at all.
   **In the window** (`obdmind ui`) the same confirmation is a dialog: it shows the exact
   requests and sends them only after `yes` is typed in it. The window runs only plans it made
   and showed itself, once each; it is approved as "<user> (obdmind ui)". In the browser
   version the page calls OBDMind on `127.0.0.1` with a random key only that page has, and
   calls from other web pages are refused. See [The OBDMind window](ui.md).
3. **Record:** the plan is saved with who approved it and when, and each step's answer
   (`results`, `ran_at`). A recipe that worked can be sent to the developer with
   `obdmind share recipe` ([Sending files to the developer](send-to-developer.md)).

Plans from recipes not yet confirmed on a real vehicle carry a warning above the prompt. Recipes
are marked confirmed in the profile once they worked (`verified: true`, `clear_verified: true`). A
recipe in a shared family profile lists the models it was tested on (`tested_on`,
`clear_tested_on`): on any other model of the family the plan says "tested on X, not yet on this
model" and shows the same warning.

Service-reset recipes should read the values before and after the write, so the result is visible.

## The audit log

`~/.obdmind/audit.jsonl` has one line per event: plan start and end, every change sent with its
answer, and every refused request.

```json
{"t": "2026-12-04T08:10:16.808", "event": "change", "addr": "bmw:12", "request": "14 FF FF", "answer": "54 FF FF", "why": "plan 834d6d38"}
```

## AI agents

The MCP server offers read tools and plan-making tools, and no tool that runs a plan. An agent
can prepare a change; a person runs it. `plan run` refuses a `yes` that does not come from an
interactive terminal, so a script or an agent with a shell cannot pipe one in; a program that
fakes a terminal could still get past it. Give agents the MCP server, not a shell, when they work
with a real vehicle.

## Not disturbing the vehicle's own traffic

A scan tool that guesses the bus speed can put frames on a CAN bus at the wrong speed; modules
then log communication faults (U-codes), and some light the check-engine lamp. OBDMind lets the
adapter find the bus (it tries the common CAN 500 kbps first) and never tries speeds of its own.
The address search runs only on a CAN 500 kbps bus, keeps to the identifier ranges vehicles use
for diagnostics, and stops at the first bus error the adapter reports.

## Practical advice

- Battery: keep the voltage up (charger or engine running) for anything longer than a code read.
- Clear codes only after reading and recording them. A clear also resets the OBD-II readiness
  monitors.
- Unknown modules (`module-xx` in a profile) answered a code read; that does not mean any other
  request is safe for them.
