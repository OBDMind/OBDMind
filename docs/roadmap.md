# Roadmap

Scope for now: read and clear codes, service-reminder reset, and recording generic OBD-II sensors
to a file (`obdmind log`). Manufacturer sensors come later.

## Done

- Links: OBDLink MX / ELM327 (incl. extended addressing without `ATCEA`), BMW ENET (HSFZ, DoIP),
  simulator, record and replay.
- Protocols: OBD-II, UDS, KWP2000, GMLAN, ISO-TP.
- Safety gate, plans, audit log; CLI; MCP server.
- Sensor recording to CSV (`obdmind log`): generic OBD-II, up to 6 PIDs per request on CAN.
- Profiles with a schema and checker; opendbc import for 14 makes.
- Scan without a profile, with captures and draft profiles.
- Trouble codes explained: structure, state and failure type for every code; about 250 standard
  code descriptions; per-make tables; your own notes (`obdmind codes --add`).
- VIN decoding (offline and NHTSA vPIC) and profile matching by model year and model.
- Codes read and cleared on real cars: BMW Z4 E89, Chevrolet Corvette C7; codes read on an Audi A5.

## Next

1. **Service reset:** confirm the first recipe on a real vehicle (BMW condition-based service on
   cars, BMW Motorrad over ENET).
2. **ENET on a vehicle:** first run on a BMW motorcycle.
3. **Name modules:** identify the modules that profiles list only by address.
4. **More code descriptions:** grow the generic table; make tables from real vehicles.
5. **More vehicles:** profiles from contributors' scans, especially makes opendbc does not map
   (GM, BMW, Mercedes, motorcycles).
6. **MX improvements:** multi-frame transmit for long writes; manufacturer modules on the older
   buses (generic OBD-II works there already).
7. **UI:** done: the HTML report (`obdmind report`) and the window (`obdmind ui`: connect, read and
   clear codes, record sensors). Next: installers without Python, AI control through MCP, the
   service reset in the window ([plan](ui_plan.md)).
8. **Release:** publish on PyPI.
9. **Manufacturer sensors:** sensors from profiles (UDS identifiers, written from observation) in
   `obdmind log` beside the generic ones; an MCP tool to record (read-only). See
   [Recording sensors](logging.md#for-developers-more-sensors-later).
