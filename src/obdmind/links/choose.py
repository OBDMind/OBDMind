"""Pick the adapter at startup when none is given (no --link, no OBDMIND_LINK): list what is
connected (BMW ENET cable with a vehicle on it, COM ports such as an OBDLink MX paired over
Bluetooth) and ask which one to use. Only when a person is at the keyboard; tools and AI agents
must give --link."""

from __future__ import annotations

from typing import Callable, List, Optional, Tuple

Choice = Tuple[str, str]          # (link spec, what to show)


# Maker prefixes (first 3 bytes of the Bluetooth address) of OBD adapters.
BT_MAKERS = {"00043E": "OBDLink (OBD Solutions)"}


def bt_address(hwid: str) -> Optional[str]:
    r"""Remote device address of a Windows Bluetooth COM port, '' for an incoming port, None if
    the port is not Bluetooth. hwid: BTHENUM\{...}_LOCALMFG&0002\7&...&0&00043E90D1F0_C00000000"""
    if not hwid.upper().startswith("BTHENUM"):
        return None
    tail = hwid.rsplit("&", 1)[-1].split("_")[0].upper()
    if len(tail) != 12 or not all(c in "0123456789ABCDEF" for c in tail):
        return None
    return "" if tail == "000000000000" else tail


def serial_choice(device: str, description: str, hwid: str) -> Optional[Choice]:
    """One menu line for a COM port; None for a Bluetooth incoming port (no adapter answers there:
    Windows makes one incoming and one outgoing port per device, only the outgoing one works)."""
    desc = (description or "").replace(f"({device})", "").strip() or "serial port"
    addr = bt_address(hwid or "")
    if addr == "":
        return None
    if addr:
        maker = BT_MAKERS.get(addr[:6])
        desc = f"{maker} adapter over Bluetooth" if maker else f"Bluetooth device {addr}"
    return (f"mx:{device}", f"{device}: {desc}")


def serial_choices() -> List[Choice]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    for p in sorted(list_ports.comports(), key=lambda p: (len(p.device), p.device)):
        c = serial_choice(p.device, p.description, p.hwid)
        if c:
            out.append(c)
    return out


def enet_choices(timeout: float = 1.5) -> List[Choice]:
    from .enet import discover

    out = []
    for v in discover(timeout):
        vin = v.get("vin") or ""
        model = f", VIN ...{vin[-6:]}" if len(vin) == 17 else ""
        out.append((f"enet:{v['ip']}:{v['proto']}", f"BMW ENET cable: vehicle at {v['ip']} ({v['proto'].upper()}{model})"))
    return out


def candidates(enet: Callable[[], List[Choice]] = enet_choices,
               serial: Callable[[], List[Choice]] = serial_choices) -> List[Choice]:
    found: List[Choice] = []
    for source in (enet, serial):
        try:
            found += source()
        except OSError:
            pass
    return found + [("sim:demo", "simulated demo car (no adapter needed)")]


def ask(choices: List[Choice], read: Callable[[str], str] = input,
        write: Callable[[str], None] = print) -> Optional[str]:
    """Show a numbered list and return the chosen link spec (None if the person gives up)."""
    real = [c for c in choices if not c[0].startswith("sim:")]
    write("Which adapter?" if real else "No adapter found (is it plugged in / paired, and the vehicle on?).")
    for i, (_, label) in enumerate(choices, 1):
        write(f"  {i}. {label}")
    default = 1 if len(real) == 1 else None
    prompt = f"Number [{default}]: " if default else "Number (Enter to stop): "
    for _ in range(3):
        try:
            answer = read(prompt).strip()
        except EOFError:
            return None
        if not answer and default:
            return choices[default - 1][0]
        if not answer:
            return None
        if answer.isdigit() and 1 <= int(answer) <= len(choices):
            return choices[int(answer) - 1][0]
        write(f"Type a number from 1 to {len(choices)}.")
    return None
