"""UI 1: a static, self-contained HTML report of one read (no server, no JavaScript).

    obdmind --link mx:auto report          read the vehicle, write the report, open it
    obdmind report --from <capture.json>    report from a saved scan, no vehicle needed
"""

from __future__ import annotations

import datetime
import html
import pathlib
import re
import string
from typing import List, Optional

from ... import __version__, paths, units
from ..model import NA, FreezeValue, ObdDataView, ReadView, TestView

TEMPLATE = pathlib.Path(__file__).with_name("report.html")


def _e(s: object) -> str:
    return html.escape(str(s if s is not None else ""), quote=True)


def _when(iso: str) -> str:
    try:
        return datetime.datetime.fromisoformat(iso).strftime("%Y-%m-%d %H:%M")
    except (TypeError, ValueError):
        return iso or ""


def _rows(view: ReadView) -> str:
    out: List[str] = []
    for m in view.modules:
        n = len(m.codes)
        if not m.answered:
            count = f'<span class="noanswer">{_e(m.note or "no response")}</span>'
        elif m.note and not n:
            count = f'<span class="small">{_e(m.note)}</span>'
        else:
            count = f'<span class="count {"some" if n else "zero"}">{n} code{"" if n == 1 else "s"}</span>'
        quiet = "" if n else " quiet"
        out.append(f'    <tr class="module{quiet}"><td>{_e(m.name)}</td><td class="addr">{_e(m.address)}</td>'
                   f"<td>{count}</td><td></td></tr>")
        for c in m.codes:
            if c.description and c.description != NA:
                desc = _e(c.description)
                if c.description_source:
                    desc += f'<div class="small">{_e(c.description_source)}</div>'
            else:
                desc = f'<span class="na">{NA}</span>'
            extra = "; ".join(x for x in (c.failure_type and f"failure type: {c.failure_type}", c.category) if x)
            if extra:
                desc += f'<div class="small">{_e(extra)}</div>'
            status = f' <span class="small">(0x{c.status:02X})</span>' if c.status is not None else ""
            out.append(f'    <tr class="code"><td class="code">{_e(c.code)}</td><td></td>'
                       f"<td>{desc}</td><td>{_e(c.state)}{status}</td></tr>")
    if not out:
        out.append('    <tr><td colspan="4" class="na">No modules were read.</td></tr>')
    return "\n".join(out)


def _value(v: FreezeValue) -> str:
    return _e(units.text(v.value, v.unit))


def _freeze(view: ReadView) -> str:
    """Freeze frame section, after the code table: what an emissions ECU recorded when it
    stored a code."""
    out = ["<h2>Freeze frame</h2>",
           '<p class="small">Readings the engine or emissions computer saved at the moment it stored '
           "a trouble code (generic OBD-II mode 02).</p>"]
    if view.freeze_frames is None:
        why = f"could not be read: {view.freeze_note}" if view.freeze_note else "was not read"
        out.append(f'<p class="na">The freeze frame {_e(why)}.</p>')
    elif not view.freeze_frames:
        out.append("<p>No freeze frame is stored.</p>")
    for f in view.freeze_frames or []:
        desc = _e(f.description) if f.description and f.description != NA else f'<span class="na">{NA}</span>'
        out.append(f'<h3><span class="code">{_e(f.code)}</span> {desc} '
                   f'<span class="addr">ECU {_e(f.ecu)}</span></h3>')
        rows = [f"    <tr><td>{_e(v.name)}</td><td>{_value(v)}</td></tr>" for v in f.values]
        if not rows:
            rows = ['    <tr><td colspan="2" class="na">No readings came with this freeze frame.</td></tr>']
        out += ['<table class="freeze">', "  <thead><tr><th>Reading</th><th>Value</th></tr></thead>",
                "  <tbody>", *rows, "  </tbody>", "</table>"]
    return "\n".join(out)


def _table(head: List[str], rows: List[List[str]], cls: str = "data") -> List[str]:
    """Cells already escaped."""
    out = [f'<table class="{cls}">', "  <thead><tr>" + "".join(f"<th>{h}</th>" for h in head) + "</tr></thead>",
           "  <tbody>"]
    out += ["    <tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows]
    return out + ["  </tbody>", "</table>"]


def _missing(obd: Optional[ObdDataView], part: str, what: str) -> Optional[str]:
    """The paragraph for a part that was not read, or None when there is data to show."""
    if obd is None:
        verb = "was" if what == "Vehicle information" else "were"
        return f'<p class="na">{_e(what)} {verb} not read.</p>'
    if part in obd.errors:
        return f'<p class="na">{_e(what)} could not be read: {_e(obd.errors[part])}.</p>'
    return None


def _state(s: Optional[str]) -> str:
    if s is None:
        return '<span class="na">not reported</span>'
    cls = {"complete": "ok", "not complete": "warn"}.get(s, "muted")
    return f'<span class="{cls}">{_e(s)}</span>'


def _readiness(obd: Optional[ObdDataView]) -> str:
    out = ["<h2>Readiness monitors</h2>",
           '<p class="small">Whether each emissions self-test has run to completion since the codes were '
           "last cleared, and during this drive cycle (generic OBD-II PIDs 01 and 41). Clearing codes "
           "resets them; they complete again over normal driving.</p>"]
    miss = _missing(obd, "readiness", "Readiness monitors")
    if miss or obd is None or obd.readiness is None:
        return "\n".join(out + [miss or '<p class="na">Readiness monitors were not read.</p>'])
    if not obd.readiness:
        return "\n".join(out + ["<p>No ECU reported readiness monitors.</p>"])
    for r in obd.readiness:
        mil = "check-engine light on" if r.mil_on else "check-engine light off"
        out.append(f'<h3>ECU <span class="addr">{_e(r.ecu)}</span> <span class="small">{_e(mil)}, '
                   f"{r.dtc_count} code{'' if r.dtc_count == 1 else 's'}, {_e(r.ignition)} ignition</span></h3>")
        out += _table(["Monitor", "Since codes cleared", "This drive cycle"],
                      [[_e(m.name) + (' <span class="small">(continuous)</span>' if m.kind == "continuous" else ""),
                        _state(m.since_clear), _state(m.this_cycle)] for m in r.monitors])
        nc = r.not_complete
        if any(m.kind != "continuous" for m in r.monitors):
            out.append(f'<p class="warn">Not complete since codes were cleared: {_e(", ".join(nc))}.</p>' if nc
                       else '<p class="ok">All supported monitors are complete.</p>')
    out.append('<p class="small">Inspection programs differ. Most US programs accept at most one '
               "monitor not complete for model year 2001 and later (two for 1996 to 2000), and the light "
               "must be off.</p>")
    return "\n".join(out)


def _num(v: object, unit: str) -> str:
    if v is None:
        return '<span class="na">-</span>'
    return _e(units.text(v, unit) if isinstance(v, (int, float)) and not isinstance(v, bool) else v)


def _test_rows(tests: List[TestView], several_ecus: bool) -> List[List[str]]:
    rows, last = [], None
    for t in tests:
        key = (t.ecu, t.monitor)
        name = "" if key == last else _e(t.monitor) + (f' <span class="addr">{_e(t.ecu)}</span>' if several_ecus else "")
        last = key
        result = ('<span class="na">-</span>' if t.passed is None
                  else '<span class="ok">pass</span>' if t.passed else '<span class="bad">fail</span>')
        rows.append([name, _e(t.test), _num(t.value, t.unit), _num(t.min, t.unit), _num(t.max, t.unit), result])
    return rows


def _tests_section(tests: Optional[List[TestView]]) -> List[str]:
    if not tests:
        return []
    failed = [t for t in tests if t.passed is False]
    out = [f'<p class="{"bad" if failed else "ok"}">{len(tests)} test result{"" if len(tests) == 1 else "s"}, '
           f"{len(failed)} outside {'their' if len(failed) != 1 else 'its'} limits.</p>"]
    several = len({t.ecu for t in tests}) > 1
    return out + _table(["Monitor", "Test", "Value", "Min", "Max", "Result"], _test_rows(tests, several), "tests")


def _monitor_tests(obd: Optional[ObdDataView]) -> str:
    out = ["<h2>On-board monitor tests</h2>",
           '<p class="small">The results and limits of the self-tests the engine computer last ran '
           "(generic OBD-II mode 06): oxygen sensors, catalyst, EVAP, EGR, misfire counts per cylinder. "
           "A result outside its limits points at the part even before a code is set. Tests numbered 80 and "
           "up are the manufacturer's own.</p>"]
    miss = _missing(obd, "monitor_tests", "On-board monitor tests")
    if miss or obd is None:
        return "\n".join(out + [miss or ""])
    if not obd.can:
        return "\n".join(out + ['<p class="na">Not read on this older vehicle bus, where the results use a '
                                "different format; see the oxygen sensor tests below.</p>"])
    if not obd.monitor_tests:
        return "\n".join(out + ["<p>No ECU reported on-board test results.</p>"])
    return "\n".join(out + _tests_section(obd.monitor_tests))


def _o2_tests(obd: Optional[ObdDataView]) -> str:
    out = ["<h2>Oxygen sensor tests</h2>",
           '<p class="small">Oxygen sensor test results on older vehicle buses (generic OBD-II mode 05).</p>']
    miss = _missing(obd, "o2_tests", "Oxygen sensor tests")
    if miss or obd is None:
        return "\n".join(out + [miss or ""])
    if obd.can:
        return "\n".join(out + ['<p class="na">Not used on CAN vehicles: their oxygen sensor results are part '
                                "of the on-board monitor tests above.</p>"])
    if not obd.o2_tests:
        return "\n".join(out + ["<p>No ECU reported oxygen sensor test results.</p>"])
    return "\n".join(out + _tests_section(obd.o2_tests))


def _current(obd: Optional[ObdDataView]) -> str:
    out = ["<h2>Current data</h2>",
           '<p class="small">One reading of every value the emissions computers report (generic OBD-II '
           "mode 01), taken while making this report.</p>"]
    miss = _missing(obd, "current_data", "Current data")
    if miss or obd is None or obd.current_data is None:
        return "\n".join(out + [miss or '<p class="na">Current data were not read.</p>'])
    shown = {ecu: vals for ecu, vals in obd.current_data.items() if vals}
    if not shown:
        out.append("<p>No ECU reported current data.</p>")
    for ecu, vals in shown.items():
        if len(shown) > 1:
            out.append(f'<h3>ECU <span class="addr">{_e(ecu)}</span></h3>')
        out += _table(["Reading", "Value"], [[_e(v.name), _value(v)] for v in vals], "freeze")
    for ecu, pids in obd.other_supported.items():
        out.append(f'<p class="small">Also supported by {_e(ecu)}, not decoded by OBDMind: PID '
                   f"{_e(', '.join(pids))}.</p>")
    return "\n".join(out)


def _vehicle_info(obd: Optional[ObdDataView]) -> str:
    out = ["<h2>Vehicle information</h2>",
           '<p class="small">What the emissions computers report about themselves (generic OBD-II mode 09): '
           "software calibration, its check number, and how often each monitor has run in normal "
           "driving.</p>"]
    miss = _missing(obd, "vehicle_info", "Vehicle information")
    if miss or obd is None or obd.vehicle_info is None:
        return "\n".join(out + [miss or '<p class="na">Vehicle information was not read.</p>'])
    if not obd.vehicle_info:
        return "\n".join(out + ["<p>No ECU reported vehicle information.</p>"])
    for i in obd.vehicle_info:
        out.append(f'<h3>ECU <span class="addr">{_e(i.ecu)}</span> {_e(i.name)}</h3>')
        rows = [["Calibration ID", _e(c)] for c in i.calibration_ids]
        rows += [["Calibration verification number", _e(c)] for c in i.cvns]
        if i.in_use:
            rows += [["Drive cycles meeting the OBD monitoring conditions", _e(i.in_use.get("drive cycles"))],
                     ["Ignition cycles", _e(i.in_use.get("ignition cycles"))]]
        if rows:
            out += _table(["Item", "Value"], rows, "freeze")
        mons = (i.in_use or {}).get("monitors") or []
        if mons:
            def ratio(m: dict) -> str:
                c, n = m.get("completed") or 0, m.get("conditions met") or 0
                return f"{c / n:.2f}" if n else "-"
            out.append('<p class="small">In-use performance: how many times each monitor completed, '
                       "against the drives in which it could have run.</p>")
            out += _table(["Monitor", "Completed", "Conditions met", "Ratio"],
                          [[_e(m.get("name")), _e(m.get("completed")), _e(m.get("conditions met")), _e(ratio(m))]
                           for m in mons], "freeze")
    return "\n".join(out)


def _sensors(obd: Optional[ObdDataView]) -> str:
    """What `obdmind log` can record on this vehicle: the decodable PIDs it reported (current data),
    by the names people type."""
    from ...protocols import j1979

    out = ["<h2>Sensors you can record</h2>",
           '<p class="small">These sensors can be recorded to a spreadsheet file (CSV) with time stamps, '
           "for a set time: <code>obdmind --link mx:auto log</code> records the basic set (marked "
           "&#9679;) until Ctrl+C; name others to pick them, e.g. "
           "<code>obdmind --link mx:auto log rpm,coolant,speed --for 10m</code>. "
           "In the OBDMind window: Record sensors. Files go to my-data/logs.</p>"]
    if obd is None or obd.current_data is None:
        return "\n".join(out + ['<p class="na">The supported sensors were not read.</p>'])
    seen, rows = set(), []
    several = sum(1 for v in obd.current_data.values() if v) > 1
    for ecu, vals in obd.current_data.items():
        for v in vals:
            try:
                pid = int(v.pid, 16)
            except (TypeError, ValueError):
                continue
            name = j1979.SENSOR_NAMES.get(pid)
            if not name or name in seen:
                continue
            seen.add(name)
            unit = units.show(1.0, v.unit)[1] if v.unit else ""
            row = ["&#9679;" if name in j1979.BASIC else "", f"<code>{_e(name)}</code>", _e(v.name), _e(unit)]
            rows.append(row + ([f'<span class="addr">{_e(ecu)}</span>'] if several else []))
    if not rows:
        return "\n".join(out + ["<p>The vehicle reported no sensors OBDMind can record.</p>"])
    head = ["Basic", "Name", "Sensor", "Unit"] + (["ECU"] if several else [])
    return "\n".join(out + _table(head, rows, "freeze"))


def _obd_sections(view: ReadView) -> str:
    obd = view.obd
    return "\n\n".join((_readiness(obd), _monitor_tests(obd), _o2_tests(obd), _current(obd), _vehicle_info(obd),
                        _sensors(obd)))


def render(view: ReadView) -> str:
    meta = [x for x in (
        view.vin and f"VIN {_e(view.vin)}",
        f"profile {_e(view.profile)}" if view.profile else _e(view.method),
        (view.adapter or view.link) and f"adapter {_e(view.adapter or view.link)}",
        view.battery_v is not None and f"battery {view.battery_v:.1f} V",
        view.bus and f"bus {_e(view.bus)}",
        view.time and f"read {_e(_when(view.time))}",
        view.duration_s is not None and f"{view.duration_s:.0f} s",
    ) if x]
    notes = ""
    if view.notes:
        notes = '<p class="small">' + "<br>".join(_e(n) for n in view.notes) + "</p>"
    tpl = string.Template(TEMPLATE.read_text(encoding="utf-8"))
    return tpl.substitute(
        version=_e(__version__), title=_e(view.title), title_text=_e(view.title),
        meta="".join(f"<span>{m}</span>" for m in meta),
        modules_answered=view.modules_answered, total_codes=view.total_codes,
        no_answer=sum(1 for m in view.modules if not m.answered),
        rows=_rows(view), freeze=_freeze(view), obd=_obd_sections(view), notes=notes)


def default_path(view: ReadView) -> pathlib.Path:
    slug = re.sub(r"[^a-z0-9]+", "-", view.title.lower()).strip("-")[:48] or "vehicle"
    try:
        stamp = datetime.datetime.fromisoformat(view.time).strftime("%Y%m%d-%H%M%S")
    except (TypeError, ValueError):
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S")
    return paths.reports_dir() / f"{slug}-{stamp}.html"


def write_report(view: ReadView, path: Optional[pathlib.Path] = None) -> pathlib.Path:
    path = pathlib.Path(path) if path else default_path(view)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(render(view), encoding="utf-8")
    return path
