# AI agents (MCP)

OBDMind includes an MCP server, so an AI assistant can work with a vehicle: identify it, scan
every module, read and explain codes, and prepare plans for a person to run.

## Set up

```
pip install -e ".[mcp]"      # adds the MCP server (the optional "mcp" extra); with install.bat: install mcp
```

**Claude Code:**

```
claude mcp add obdmind -- obdmind mcp
```

**Claude Desktop** (`claude_desktop_config.json`):

```json
{"mcpServers": {"obdmind": {"command": "obdmind", "args": ["mcp"]}}}
```

Any MCP client that starts a stdio server works the same way. To preset the adapter and
profile, put the global options before `mcp`: `obdmind --link mx:auto --profile bmw-z4-e89 mcp`
(or set `OBDMIND_LINK`). Otherwise the agent calls `connect` first.

## Tools

| Tool | Reads or plans |
|---|---|
| `connect(link, profile?)` | open `mx:auto`, `enet:auto`, `sim:demo`, ... |
| `list_profiles`, `use_profile(profile)` | choose a vehicle profile |
| `identify` | VIN, decoded vehicle (year, model, engine) and matching profiles |
| `decode_vin(vin)` | decode a VIN without a vehicle |
| `explain_codes(codes, make?, module?)` | meaning, form and failure type of codes, without a vehicle |
| `scan_vehicle(make?, deep?)` | no profile needed: every module, identification and codes; writes a capture and a draft profile |
| `discover_modules` | modules in the profile's address range |
| `module_ident(module)` | identification of one module |
| `scan_dtcs(modules?, generic?)` | trouble codes from all modules, plus the generic OBD-II freeze frames, readiness monitors, mode 06 test results, current data and mode 09 information (`obd_data`) |
| `read_freeze_frame` | generic OBD-II freeze frame: what the engine ECU recorded when it stored a code, with each value in the user's units |
| `read_did(module, did)` | one UDS data identifier |
| `send_read_request(module, request_hex)` | any read-only request (the safety gate refuses others) |
| `service_status`, `service_reset_parameters` | service-reminder values and what a reset needs |
| `plan_service_reset(params)`, `plan_clear_dtcs(modules?, generic?)` | write a plan file; nothing is sent |

There is no tool that runs a plan. The agent tells the person the plan id; the person reviews
it and runs `obdmind plan run` in their own terminal.

## Example prompts

- "Connect to mx:auto, scan every module and explain the codes."
- "Which modules answered but are not in the profile?"
- "Prepare a plan that clears only the engine codes."
- "Compare this scan with the one from last month."

## Notes for agents

- Read before you plan: show the person the codes and what they mean first.
- Codes are reported with status bytes; a code can be stored (past) without being active.
- Every code carries `description_source`: the generic or make table, the user's private data or
  their own notes. Codes with no description are manufacturer codes OBDMind does not know yet;
  say so rather than guess, and suggest `obdmind codes ... --add` once the meaning is found.
- Never ask the person to pipe `yes` into `obdmind plan run`; they should read the plan.
