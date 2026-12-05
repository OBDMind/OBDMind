"""Pick the adapter at startup when none is given (no --link, no OBDMIND_LINK): list what is
connected (BMW ENET cable with a vehicle on it, COM ports such as an OBDLink MX paired over
Bluetooth) and ask which one to use. Only when a person is at the keyboard; tools and AI agents
must give --link."""

from __future__ import annotations

from typing import Callable, Dict, List, Optional, Tuple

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


def bt_names() -> Dict[str, str]:
    """Names of the Bluetooth devices paired with this Windows PC ("OBDLink MX"), by address
    ("00043E90D1F0"), from the registry. {} on other systems or when it cannot be read."""
    try:
        import winreg
    except ImportError:
        return {}
    out: Dict[str, str] = {}
    try:
        root = winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE,
                              r"SYSTEM\CurrentControlSet\Services\BTHPORT\Parameters\Devices")
    except OSError:
        return {}
    i = 0
    while True:
        try:
            addr = winreg.EnumKey(root, i)
        except OSError:
            break
        i += 1
        try:
            raw, _ = winreg.QueryValueEx(winreg.OpenKey(root, addr), "Name")
        except OSError:
            continue
        name = bytes(raw).split(b"\x00")[0].decode("utf-8", "replace").strip() if isinstance(raw, bytes) else str(raw)
        if name:
            out[addr.upper()] = name
    return out


def _obd_name(name: str) -> bool:
    return any(w in name.upper() for w in OBD_WORDS)


def serial_choice(device: str, description: str, hwid: str,
                  names: Optional[Dict[str, str]] = None) -> Optional[Choice]:
    """One menu line for a COM port; None for a Bluetooth incoming port (no adapter answers there:
    Windows makes one incoming and one outgoing port per device, only the outgoing one works).
    names: paired Bluetooth device names by address (bt_names)."""
    desc = (description or "").replace(f"({device})", "").strip() or "serial port"
    addr = bt_address(hwid or "")
    if addr == "":
        return None
    if addr:
        name = (names or {}).get(addr, "")
        maker = BT_MAKERS.get(addr[:6])
        if name and (maker or _obd_name(name)):
            desc = f"{name} adapter over Bluetooth"
        elif maker:
            desc = f"{maker} adapter over Bluetooth"
        else:
            desc = f"Bluetooth device {name or addr}"
    else:
        desc += " (other serial port: a USB OBD adapter, or some other device)"
    return (f"mx:{device}", f"{device}: {desc}")


def likely_adapter(choice: Choice) -> bool:
    """An ENET cable with a vehicle on it, or a Bluetooth device from a known OBD adapter maker
    or named like one."""
    return choice[0].startswith("enet:") or " adapter over Bluetooth" in choice[1]


def port_name(device: str) -> str:
    """The paired Bluetooth name of a COM port ("OBDLink MX"), '' when not Bluetooth or unknown."""
    try:
        from serial.tools import list_ports
    except ImportError:
        return ""
    for p in list_ports.comports():
        if p.device.upper() == device.upper():
            addr = bt_address(p.hwid or "")
            return bt_names().get(addr, "") if addr else ""
    return ""


def serial_choices() -> List[Choice]:
    try:
        from serial.tools import list_ports
    except ImportError:
        return []
    out = []
    names = bt_names()
    for p in sorted(list_ports.comports(), key=lambda p: (len(p.device), p.device)):
        c = serial_choice(p.device, p.description, p.hwid, names)
        if c:
            out.append(c)
    return out


OBD_WORDS = ("OBD", "ELM", "STN", "SCANTOOL", "VGATE", "VEEPEAK", "ICAR", "V-LINK")   # in a port's name or description


def adapter_ports(ports: Optional[List[Tuple[str, ...]]] = None,
                  names: Optional[Dict[str, str]] = None) -> List[str]:
    """Serial ports that may be an OBD adapter, most likely first, read from this computer's own
    port list (Windows, macOS, Linux). ports: [(device, hwid, description)] for tests.

    1. Windows Bluetooth ports of a known OBD adapter maker (OBDLink), or paired under an OBD
       name ("OBDII", "Vgate iCar"; names: bt_names()).
    2. Any port whose name or description says OBD / ELM / STN ... (USB adapters such as the
       OBDLink SX/EX; on a Mac the Bluetooth port is named after the device, /dev/cu.OBDLinkMX...).
    3. Other Bluetooth ports: Windows outgoing ones, Linux /dev/rfcomm*, Mac /dev/cu.*Bluetooth*.
    Other USB serial ports (development boards, GPS, ...) are never tried."""
    if ports is None:
        try:
            from serial.tools import list_ports
        except ImportError:
            return []
        ports = [(p.device, p.hwid or "", " ".join(x for x in (p.description, p.manufacturer, p.product) if x))
                 for p in list_ports.comports()]
        names = bt_names() if names is None else names
    ranks: List[Tuple[int, str]] = []
    for item in ports:
        device, hwid = item[0], item[1]
        text = f"{device} {item[2] if len(item) > 2 else ''}".upper()
        addr = bt_address(hwid)
        if addr == "":
            continue                                    # Windows incoming Bluetooth port: never an adapter
        if addr and (addr[:6] in BT_MAKERS or _obd_name((names or {}).get(addr, ""))):
            rank = 1
        elif any(w in text for w in OBD_WORDS):
            rank = 2
        elif addr or "RFCOMM" in text or ("/DEV/CU." in text and "BLUETOOTH" in text):
            rank = 3
        else:
            continue
        ranks.append((rank, device))
    ranks.sort(key=lambda r: (r[0], len(r[1]), r[1]))
    return [d for _, d in ranks]


bluetooth_ports = adapter_ports          # older name


def answers_like_adapter(port: str, wait: float = 3.0) -> bool:
    """True if an ELM327 / STN adapter (OBDLink) answers ATI on this port. Only adapter commands:
    nothing reaches the vehicle."""
    import time

    try:
        import serial

        with serial.Serial(port, 115200, timeout=0.1, write_timeout=wait) as s:
            s.reset_input_buffer()
            s.write(b" ATI\r")      # no leading CR: an empty line repeats the last command
            buf, end = b"", time.monotonic() + wait
            while time.monotonic() < end and b">" not in buf:
                buf += s.read(256)
    except (OSError, ValueError, ImportError):          # SerialException is an OSError
        return False
    text = buf.decode("ascii", "replace").upper()
    return "ELM" in text or "STN" in text or "OBDLINK" in text


def find_adapter(ports: Optional[List[str]] = None,
                 probe: Callable[[str], bool] = answers_like_adapter) -> str:
    """The port of the OBD adapter (for mx:auto), found on this computer: see adapter_ports. Plain
    USB serial ports could be anything (a development board, a GPS) and are picked by hand."""
    from ..errors import LinkError

    tried = adapter_ports() if ports is None else ports
    for port in tried:
        if probe(port):
            return port
    where = f" (tried {', '.join(tried)})" if tried else " (no Bluetooth or OBD port found)"
    raise LinkError("no OBD adapter answered" + where + ". Plug the adapter into the vehicle, turn "
                    "the ignition on and check it is paired in Windows Bluetooth settings. A USB "
                    "adapter: give its port (--link mx:COM<number>; obdmind ports lists them), or run obdmind without --link to "
                    "pick from a list.")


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
    found.sort(key=lambda c: not likely_adapter(c))      # OBD adapters first, other ports after
    return found + DEMOS


DEMOS: List[Choice] = [("sim:demo", "simulated car (demo, no adapter needed)"),
                       ("sim:motorrad-demo", "simulated BMW motorcycle (demo, has a service reset)")]


def ask(choices: List[Choice], read: Callable[[str], str] = input,
        write: Callable[[str], None] = print) -> Optional[str]:
    """Show a numbered list and return the chosen link spec (None if the person gives up)."""
    real = [c for c in choices if not c[0].startswith("sim:")]
    likely = [c for c in choices if likely_adapter(c)]
    write("Which adapter?" if real else "No adapter found (is it plugged in / paired, and the vehicle on?).")
    for i, (_, label) in enumerate(choices, 1):
        write(f"  {i}. {label}")
    one = likely if likely else real
    default = choices.index(one[0]) + 1 if len(one) == 1 else None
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
