# Vehicle profiles

A profile tells OBDMind what a vehicle has: the modules and how to reach them, where its
service-reminder data is, and the recipe for resetting it. Profiles are data (YAML), so adding a
vehicle means adding a file, not code.

```
profiles/
  generic/obd2.yaml          any OBD-II vehicle (emissions codes only)
  bmw/z4-e89.yaml            BMW cars, D-CAN
  bmw/motorrad-r1250gs.yaml  BMW motorcycles, ENET
  <make>/opendbc/*.yaml      GENERATED from comma.ai opendbc (14 makes)
  <make>/<model>.yaml        add more makes the same way: ford/, gm/, toyota/, honda/, ...
  generic/codes.yaml         descriptions of standard trouble codes
  <make>/codes.yaml          a make's own trouble codes (see docs/codes.md)
  codes.schema.json          the code-table format
  _template/vehicle.yaml     start here
  THIRD_PARTY.md             licenses of generated data
  schema.json                the profile format (JSON Schema)
```

Check your work with `obdmind profiles --check`. Editors with YAML support (VS Code + the YAML
extension) read the `# yaml-language-server: $schema=...` line at the top of a profile and
complete and check fields as you type.

Profiles are licensed **CC0 1.0** (public domain, see `LICENSE` in this folder), separately from
the code (MIT), so the vehicle knowledge can be reused by any tool. Generated files keep the
license of their source (see `THIRD_PARTY.md`: opendbc is MIT).

## Layers: generated and curated

- **Generated** profiles (`<make>/<source>/`, e.g. `toyota/opendbc/`) come from an importer in
  `tools/` and are rewritten every time it runs. Never edit them.
  `python tools/import_opendbc.py` (or `--makes toyota,ford`) refreshes them
  from comma.ai's opendbc: each model's modules, CAN addresses (incl. sub-addresses like
  `can:750.0F` and 29-bit `can:18DA30F1`), identification requests and firmware versions, plus an
  `any-model.yaml` per make with every address seen on any model.
- **Curated** profiles are written by people (or from captures) and add what was confirmed:
  ```yaml
  id: toyota-rav4-2019
  extends: toyota-rav4-tss2-opendbc      # inherit modules, addresses, firmware versions
  verified: true
  modules:
    - {name: abs, protocol: kwp, verified: true}   # merged into the inherited 'abs' module
  ```
  Fields you set win; modules are merged by name; everything else is inherited.

## Rules for contributions

- Write profiles from what you observed on **your own vehicle** (module scans, captures, reading
  back values you know, such as the odometer). Facts like "identifier E12D holds the distance to
  service, 2 bytes, km" are fine.
- **Do not copy** manufacturer documentation, dealer-tool files (ISTA, SGBD, ODX, PDX) or their
  descriptive texts into this folder. Those stay in each user's own `private/` data folder.
- Mark what you confirmed: `verified: true` on a module, a status item or a reset recipe only
  after it worked on a real vehicle. Say which vehicle in the pull request.
- Every service-reset recipe should read the values before and after the write, so the result is
  visible in the plan output.

Your own profiles can also live in `~/.obdmind/profiles/` (or `$OBDMIND_PROFILES`); a profile
there overrides one with the same id here.
