# Trouble codes

Every code OBDMind reads comes with three kinds of information:

```
P0202-67     Fuel injector circuit, cylinder 2
             confirmed  (status 0x08)
             failure type: signal incorrect after event
             powertrain, standard code (same meaning on every vehicle), fuel and air metering (injector circuits); text: generic table
```

1. **What the code's form says** (always): the system (powertrain, chassis, body, network),
   whether it is a standard code or a manufacturer's own, the subsystem for standard codes, and
   the failure type byte that UDS and GMLAN add (`-67`).
2. **Its state in words**, from the status byte: active now, confirmed, pending, stored but not
   active, warning light requested. For OBD-II: confirmed (mode 03), pending (07), permanent (0A).
3. **A description**, when one of the tables knows the code. Where it came from is shown.

## Description tables

| Layer | File | What |
|---|---|---|
| generic | `profiles/generic/codes.yaml` | standard codes (P0, P2, P34-P39, U0, B0, C0), CC0 |
| make | `profiles/<make>/codes.yaml` | a make's own codes, often per module, CC0 |
| private | `<data>/<make>/dtc/*.json` | manufacturer tables you have; never committed |
| your notes | `~/.obdmind/profiles/<make>/codes.yaml` | what you found out yourself |

Later layers win. The generic table answers only for codes in standard ranges, so a
manufacturer's number that happens to look like `P0420` is never given the standard text.
Manufacturer numbers repeat across modules (BMW `3429` in the engine module is not `3429` in the
transmission), so make entries usually name the module.

## Look up a code

```
obdmind codes P0420 U0100 P0202-67           # no vehicle needed
obdmind codes 3429 --make bmw --module dme
```

AI agents use the MCP tool `explain_codes`.

## Record what a code means

When you have found out what a code means on your vehicle:

```
obdmind codes 3429 --make bmw --module dme --add "Oil pressure sensor implausible before start" --note "gone after replacing the sensor"
```

It goes into your notes (`~/.obdmind/profiles/bmw/codes.yaml`) and is used from then on. To
share it, copy the entry into `profiles/<make>/codes.yaml` in a pull request.

## Writing descriptions

- One short sentence: what is wrong, and where (bank, cylinder, sensor).
- Your own words. Do not copy texts from manufacturer documentation, dealer tools or commercial
  code databases; the meaning of a code is a fact, someone's wording of it is not.
- For make tables: give the `module`, the `models` you saw it on, and how you know (`note`).
  Set `verified: true` only when the meaning was confirmed on a real vehicle.
- `obdmind profiles --check` validates code tables too (`profiles/codes.schema.json`).
