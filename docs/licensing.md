# Data and licensing

| What | License |
|---|---|
| Code | MIT ([`LICENSE`](../LICENSE)) |
| Vehicle profiles (`profiles/`) | CC0 1.0 ([`profiles/LICENSE`](../profiles/LICENSE)), so any tool can reuse them |
| Generated profiles (`profiles/<make>/opendbc/`) | from [comma.ai opendbc](https://github.com/commaai/opendbc), MIT; see [`profiles/THIRD_PARTY.md`](../profiles/THIRD_PARTY.md) |

## Manufacturer data stays private

Dealer-tool files, SGBD / ODX / PDX documentation and manufacturer trouble-code texts are the
manufacturer's copyright. They are **never committed**. Keep them in:

- `private/<make>/` in a checkout (ignored by git except its README and `_template/`), or
- `$OBDMIND_DATA`, or `~/.obdmind/data`.

OBDMind reads them at run time, for example to describe trouble codes or build identifier
catalogues (`obdmind catalog`). See [`private/README.md`](../private/README.md) for the layout.

## Writing profiles

Write profiles from what you observed on your own vehicle: module scans, captures, values you
can check (such as the odometer). Addresses, identifiers and data layouts are facts. Do not copy
descriptive texts from manufacturer documentation or dealer software.

Reverse engineering for interoperability and vehicle repair is protected in the US (DMCA
1201(f) and the Copyright Office exemption for vehicle diagnosis and repair) and in the EU
(Software Directive).

## Your VIN

The online VIN decoder sends the VIN to NHTSA vPIC (nothing else). `--offline` or
`OBDMIND_OFFLINE=1` turns it off.

### Captures contain your VIN

`obdmind scan` hides the VIN's serial part in captures unless `--keep-vin`. Recordings
(`--record`) keep everything: remove the VIN before sharing one.

## Contributions

Sign off your commits (`git commit -s`, the Developer Certificate of Origin) and confirm that
profile data was not copied from dealer software.
