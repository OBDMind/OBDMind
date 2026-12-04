# Vehicle profiles

A profile is a YAML file that describes a vehicle: its modules and how to reach them, which
request reads or clears each module's codes, where the service-reminder data is, and the recipe
for resetting it. Adding a vehicle means adding a file, not code.

Contribution rules and the folder layout: [`profiles/README.md`](../profiles/README.md).
Format: [`profiles/schema.json`](../profiles/schema.json) (JSON Schema). A commented example:
[`profiles/_template/vehicle.yaml`](../profiles/_template/vehicle.yaml).

## Example

```yaml
# yaml-language-server: $schema=../schema.json
id: bmw-z4-e89
name: BMW Z4 E89 (2009-2016)
make: bmw
verified: false
links: [mx, sim]
match:
  wmi: [WBA, WBS]
scan: {scheme: bmw, from: 0x00, to: 0xFF}
modules:
  - {name: dme, address: "bmw:12", protocol: kwp, dtc_request: "18 02 FF FF",
     clear_request: "14 FF FF", clear_verified: true, verified: true,
     description: "engine (N20, MEVD17.2)"}
service:
  status: []
```

## Fields

| Field | |
|---|---|
| `id`, `name`, `make` | identity; `make` is the folder name |
| `match` | `wmi` (first 3 VIN characters), optional `vin` regex, `years: [first, last]` (model year, decoded offline) and `model` regex (model name from the online decoder). Unknown year or model never excludes a profile |
| `extends` | inherit another profile; modules merge by name |
| `scan` | address range for `obdmind modules` |
| `modules[]` | `name`, `address`, `protocol` (`uds`, `kwp`, `gmlan`, `auto`), optional `dtc_request`, `clear_request`, `clear_verified`, `fw_versions`, `description`, `verified` |
| `service.status[]` | values to read: module, identifier, type, unit, scaling |
| `service.reset` | recipe: `params` and `steps` with `{param:type}` placeholders |
| `verified` | true only after it worked on a real vehicle |

Unknown fields are errors, except names starting with `x-` (for your own notes).

## Where profiles come from

- **Generated:** `profiles/<make>/opendbc/` from comma.ai opendbc (`tools/import_opendbc.py`):
  module addresses and firmware versions for about 240 models. Never edit them by hand.
- **Curated:** written by people from real vehicles, often starting from a scan's draft.
- **Drafts:** `obdmind scan` writes one to `~/.obdmind/profiles/<make>/`; edit and contribute it.

Lookup order: `$OBDMIND_PROFILES`, `~/.obdmind/profiles`, the repo's `profiles/`, the copy in the
installed package. A profile with the same id earlier in that order wins.

## Check

```
obdmind profiles --check
```

validates every profile against the schema and checks consistency (duplicate module names,
steps naming unknown modules, unused parameters). CI runs it on every push.
