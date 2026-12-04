"""UI 1: a static, self-contained HTML report of one read (no server, no JavaScript).

    obdmind --link mx:COM12 report          read the vehicle, write the report, open it
    obdmind report --from <capture.json>    report from a saved scan, no vehicle needed
"""

from __future__ import annotations

import datetime
import html
import pathlib
import re
import string
from typing import List, Optional

from ... import __version__, paths
from ..model import NA, ReadView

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


def render(view: ReadView) -> str:
    meta = [x for x in (
        view.vin and f"VIN {_e(view.vin)}",
        f"profile {_e(view.profile)}" if view.profile else _e(view.method),
        view.link and f"adapter {_e(view.link)}",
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
        rows=_rows(view), notes=notes)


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
