"""Link drivers and the link-spec parser used by the CLI, the MCP server and the UI.

Link specs:
    mx:COM12            OBDLink MX / any ELM327-compatible adapter on a COM port (115200 baud)
    elm:COM5@38400      same, with a baud rate
    enet:auto           BMW ENET cable, find the vehicle by broadcast
    enet:169.254.1.2    BMW ENET, HSFZ (default) or enet:<ip>:doip
    sim:<file>          simulated vehicle from a scenario (.yaml/.json) or a recording (.jsonl)
    sim:demo            built-in demo vehicle
"""

from __future__ import annotations

import pathlib

from .base import Address, Link
from .sim import RecordingLink, SimLink

SCENARIOS = pathlib.Path(__file__).resolve().parent.parent / "scenarios"


def open_link(spec: str, verbose: bool = False) -> Link:
    kind, _, arg = spec.partition(":")
    kind = kind.lower()
    if kind in ("mx", "elm", "stn"):
        from .elm import ElmLink

        port, _, baud = arg.partition("@")
        return ElmLink(port, int(baud) if baud else 115200, verbose=verbose)
    if kind == "enet":
        from .enet import open_enet

        return open_enet(arg or "auto", verbose=verbose)
    if kind == "sim":
        p = pathlib.Path(arg)
        if not p.exists():
            matches = sorted(SCENARIOS.glob(f"{arg or 'demo'}.*"))
            if not matches:
                raise FileNotFoundError(f"no scenario '{arg}' (built-in: "
                                        f"{', '.join(s.stem for s in SCENARIOS.glob('*.yaml'))})")
            p = matches[0]
        return SimLink.from_file(p)
    raise ValueError(f"unknown link '{spec}' (mx:COM12, enet:auto, sim:demo)")


__all__ = ["Address", "Link", "RecordingLink", "SimLink", "open_link"]
