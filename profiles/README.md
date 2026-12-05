# Vehicle profiles

A profile tells OBDMind what a vehicle has: the modules and how to reach them, where its
service-reminder data is, and the recipe for resetting it. Profiles are data (YAML), so adding a
vehicle means adding a file, not code.

```
profiles/
  generic/obd2.yaml          any OBD-II vehicle (emissions codes only)
  bmw/cars-dcan.yaml         FAMILY: BMW cars on D-CAN (shared recipes)
  bmw/z4-e89.yaml              a model: extends bmw-cars-dcan
  bmw/motorrad.yaml          FAMILY: BMW motorcycles on ENET (service reset)
  bmw/motorrad-r1250gs.yaml    a model: extends bmw-motorrad
  gm/global-a.yaml           FAMILY: GM GMLAN vehicles, about 2010-2019
  gm/chevrolet-corvette-c7.yaml  a model: extends gm-global-a
  gm/global-b.yaml           FAMILY: GM 29-bit UDS vehicles, about 2020 on
  <make>/opendbc/*.yaml      GENERATED from comma.ai opendbc (14 makes)
  <make>/<model>.yaml        add more makes the same way: ford/, gm/, toyota/, honda/, ...
  generic/codes.yaml         descriptions of standard trouble codes
  <make>/codes.yaml          a make's own trouble codes (see docs/codes.md)
  codes.schema.json          the code-table format
  _template/vehicle.yaml     start here
  THIRD_PARTY.md             licenses of generated data
  schema.json                the profile format (JSON Schema)
```

The list of profiles and their recipes is [docs/profiles.md](../docs/profiles.md); after
adding or changing one, run `python tools/list_profiles.py` to update it.

Check your work with `obdmind profiles --check`. Editors with YAML support (VS Code + the YAML
extension) read the `# yaml-language-server: $schema=...` line at the top of a profile and
complete and check fields as you type.

Profiles are licensed **CC0 1.0** (public domain, see `LICENSE` in this folder), separately from
the code (MIT), so the vehicle knowledge can be reused by any tool. Generated files keep the
license of their source (see `THIRD_PARTY.md`: opendbc is MIT).

## Families: recipes shared by many models

A recipe (service reset, code clear) usually works the same on every model of a family: every
BMW motorcycle on ENET, every BMW car on D-CAN, every GM vehicle on one electrical architecture.
So recipes live in a **family profile** (`family: true`), and model profiles extend it:

```yaml
# bmw/motorrad.yaml                        # bmw/motorrad-r1250gs.yaml
id: bmw-motorrad                           id: bmw-motorrad-r1250gs
family: true                               extends: bmw-motorrad
match: {wmi: [WB1]}                        match: {wmi: [WB1], vin: "^WB10M13"}
service:                                   modules:
  reset:                                     - {name: module-29, address: "bmw:29"}
    tested_on:
      - {profile: bmw-motorrad-r1250gs, vehicle: 2024 R 1250 GS Adventure (K51)}
    steps: [...]
```

- **Picking a profile:** when several match a VIN, the most specific wins: a model profile over
  the family it extends. A vehicle with no model profile of its own gets the family, so it still
  has the recipes.
- **Reading** with a family profile scans for modules (a family does not know every model's
  modules); a model profile reads the modules it lists. A scan writes a draft profile for the
  model that already extends the family.
- **Tested, per model:** `tested_on` (recipes) and `clear_tested_on` (a module's code clear) list
  the vehicles it worked on, with the profile used. On those profiles (and profiles extending
  them) the plan says *tested on this model*; on any other model of the family it says *tested on
  X, not yet on this model*, and the person running it sees a warning. When it works on a new
  model, add a model profile and list it.
- **Generic OBD-II** clearing (mode 04, emissions codes) needs no profile and works on any OBD-II
  vehicle: `obdmind clear`.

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
- No GitHub account? Send a scan of your vehicle (`obdmind share vehicle`) or a recipe you got
  working (`obdmind share recipe`) by email instead: see
  [Sending files to the developer](../docs/send-to-developer.md).

Your own profiles can also live in `~/.obdmind/profiles/` (or `$OBDMIND_PROFILES`); a profile
there overrides one with the same id here.
