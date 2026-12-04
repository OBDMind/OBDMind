# private/: manufacturer data (never committed)

Everything in this folder except this README and `_template/` is ignored by git (see
`.gitignore`). It holds data you have but may not redistribute: manufacturer documentation,
dealer-tool files, trouble-code texts, and your own captures (which contain your VIN).

OBDMind reads it at run time. Search order: `$OBDMIND_DATA`, this folder (when running from a
checkout), `~/.obdmind/data`.

## Layout: one folder per make

```
private/
  <make>/                  bmw, ford, gm, toyota, ... (same names as profiles/<make>/)
    sgbd/                  BMW only: SGBD documentation as Markdown (*.md), any subfolders
    dtc/                   trouble-code text tables (*.json: {"<table>": {"5DF0": "text", ...}})
    docs/                  protocol notes, references
    captures/              your scans and recordings (*.json, *.jsonl)
    signalsets/            third-party PID / signal sets (e.g. OBDb)
  _template/               empty copy of the layout above
```

Start a new make with `cp -r private/_template private/<make>`.
