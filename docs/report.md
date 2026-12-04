# The report (UI)

```
obdmind --link mx:COM12 report
```

reads the vehicle and writes one self-contained HTML page, then opens it in the browser: every
module that answered, with its address and code count, and under each module its codes with
their description (**n/a** when no table knows the code) and state (stored, active, pending).
Modules that did not answer are listed too. No AI, no server, no internet needed (except the
optional online VIN decoder, see `--offline`).

Nothing needs choosing in advance: the vehicle is identified from its VIN, a matching profile is
used when there is exactly one, and otherwise every address the make uses is scanned (slower,
and it also writes a capture and a draft profile, like `obdmind scan`). A read with a profile
saves a capture too (`~/.obdmind/captures/<profile>-read-<time>.json`, VIN hidden), so a later
read can be compared with it.

| Option | |
|---|---|
| `--from <capture.json>` | report from a saved scan, no vehicle needed (codes are described with today's tables) |
| `--scan` | scan every address even when a profile matches |
| `--out <file>` | where to write it (default `<vehicle>-<time>.html` in `reports/` of the repo when running from a checkout, otherwise `~/.obdmind/reports/`; `OBDMIND_REPORTS` overrides) |
| `--no-open` | do not open the browser |
| `--keep-vin` | show the full VIN (default: serial hidden, so the page can be shared) |

Making the report only reads; it never changes the vehicle. Each report is a dated file: keep
them to compare before and after a repair.

The report names the vehicle bus the adapter found. On CAN at 500 kbps (US vehicles from model
year 2008, most others from about then) it lists every module; on the older buses (J1850,
K-line) and on CAN at 250 kbps it lists the engine and emissions codes only (generic OBD-II), and
says so in a note.

## Code layout: adding another UI

```
src/obdmind/ui/
  model.py       ReadView: vehicle, modules, codes; built from a code read or a scan capture
  report/        this UI: report.html (template) and its renderer
```

`api.Session.read_view()` does the reading for any UI and returns a `ReadView`. A new UI (for
example a live page with Connect and Read buttons, served by `obdmind ui` on localhost) is a new
package next to `report/` that calls `read_view()` and displays the result; it can reuse
`report.html`.
