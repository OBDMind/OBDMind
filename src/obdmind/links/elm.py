"""ELM327 / STN11xx link: OBDLink MX (Bluetooth, shows up as a COM port), OBDLink SX/EX/LX and
other ELM327-compatible adapters.

The adapter does the CAN work: it adds the ISO-TP header on transmit and sends flow control on
receive. We turn headers on (ATH1, ATS1) so every received frame is printed with its CAN ID, then
rebuild messages ourselves (protocols.isotp). That works the same for normal addressing (0x7E0)
and BMW D-CAN extended addressing (TX 0x6F1 with the ECU address as the first data byte).

Commands used (ELM327 datasheet, STN1100 family reference):
  ATZ reset, ATD defaults, ATE0 echo off, ATL0 linefeeds off, ATS1 spaces on, ATH1 headers on,
  ATSPA6 automatic protocol trying 6 first, ATDPN protocol number, ATSP6 / ATSP7
  ISO 15765-4 CAN 11-bit / 29-bit 500 kbps, ATCP priority bits of a 29-bit identifier, ATCAF1 automatic formatting, ATAT0 adaptive timing off, ATST hh timeout
  (hh * 4 ms), ATSH header, ATCRA receive filter, ATCEA extended address, ATFCSH/ATFCSD/ATFCSM
  custom flow-control frame.

Finding the bus: the first generic OBD-II request goes out with ATSPA6 ("try ISO 15765-4 CAN
11-bit 500 kbps first, otherwise search every protocol"); ATDPN then says which protocol answered
and the adapter is fixed to it (ATSPh). On CAN 500 kbps everything works; on the older buses
(SAE J1850, ISO 9141-2, ISO 14230 KWP2000 on K-line) and on CAN 250 kbps only generic OBD-II is
used. The adapter does the search itself; OBDMind never tries other speeds on its own.

Limits of this first version: requests up to one CAN frame (7 bytes, 6 with
extended addressing). Longer writes need manual ISO-TP transmit (planned).
"""

from __future__ import annotations

import re
import time
from typing import Any, Dict, List, Optional, Tuple

from .. import crash
from ..errors import BusError, LinkError, NoResponse
from ..protocols import isotp
from .base import Address, Link

ERROR_REPLIES = ("CAN ERROR", "BUS ERROR", "BUS BUSY", "UNABLE TO CONNECT", "BUFFER FULL", "STOPPED",
                 "DATA ERROR", "FB ERROR", "LV RESET", "ACT ALERT", "ERR")
BUS_ERRORS = ("CAN ERROR", "BUS ERROR", "BUS BUSY", "FB ERROR")   # trouble on the vehicle bus itself
IGNORED_LINES = ("SEARCHING...", "BUS INIT: ...OK", "OK")

# ATDPN protocol numbers (ELM327 datasheet)
PROTOCOLS = {
    "1": "SAE J1850 PWM (41.6 kbaud)",
    "2": "SAE J1850 VPW (10.4 kbaud)",
    "3": "ISO 9141-2 (K-line, 5 baud init)",
    "4": "ISO 14230-4 KWP2000 (K-line, 5 baud init)",
    "5": "ISO 14230-4 KWP2000 (K-line, fast init)",
    "6": "ISO 15765-4 CAN 11-bit 500 kbps",
    "7": "ISO 15765-4 CAN 29-bit 500 kbps",
    "8": "ISO 15765-4 CAN 11-bit 250 kbps",
    "9": "ISO 15765-4 CAN 29-bit 250 kbps",
}
LEGACY = ("1", "2", "3", "4", "5")       # not CAN: 3 header bytes + data + checksum per line
CAN500 = ("6", "7")
BITS29 = ("7", "9")
SEARCH_WAIT_S = 30.0                     # a full search with two K-line inits takes ~15 s


def _raise_for(line: str, addr: Any) -> None:
    up = line.upper()
    if any(up.startswith(e) for e in BUS_ERRORS):
        raise BusError(f"{addr}: adapter reported '{line}' (errors on the vehicle bus)")
    if up == "?" or any(up.startswith(e) for e in ERROR_REPLIES):
        raise LinkError(f"{addr}: adapter reported '{line}'")


def _merge_legacy(payloads: List[bytes]) -> bytes:
    """Answers on the older buses come one line per message. Join them into the CAN form the
    OBD-II parsers expect: codes as [mode][count][hi lo]*, the VIN as 49 02 01 + 17 characters."""
    first = payloads[0]
    if first[:1] in (b"\x43", b"\x47", b"\x4a"):
        codes = b"".join(p[1:] for p in payloads if p[:1] == first[:1])
        pairs = [codes[i:i + 2] for i in range(0, len(codes) - 1, 2)]
        pairs = [p for p in pairs if p != b"\x00\x00"]
        return bytes([first[0], len(pairs)]) + b"".join(pairs)
    if first[:2] == b"\x49\x02" and len(payloads) > 1:      # VIN: numbered lines of 4 bytes
        parts = sorted((p for p in payloads if p[:2] == b"\x49\x02" and len(p) > 3), key=lambda p: p[2])
        return b"\x49\x02\x01" + b"".join(p[3:] for p in parts).lstrip(b"\x00")
    return payloads[-1]


def _is_pending(pdu: bytes) -> bool:
    return len(pdu) >= 3 and pdu[0] == 0x7F and pdu[2] == 0x78


def _frames(lines: List[str], rx: int, first: int) -> List[Tuple[int, bytes]]:
    """Raw 11-bit frame lines ('612 F1 10 3C 5A 80 ...') from rx whose first data byte is `first`."""
    out = []
    for ln in lines:
        parts = ln.strip().upper().split()
        try:
            can_id, data = int(parts[0], 16), bytes(int(b, 16) for b in parts[1:])
        except (ValueError, IndexError):
            continue
        if can_id == rx and data[:1] == bytes([first]):
            out.append((can_id, data))
    return out


def _check_errors(lines: List[str], addr: Any) -> None:
    for ln in lines:
        _raise_for(ln, addr)


class ElmLink(Link):
    name = "mx"
    schemes = frozenset({"obd", "can", "bmw"})
    traces_itself = True      # command() keeps the raw adapter traffic for crash reports

    def __init__(self, port: Any, baud: int = 115200, verbose: bool = False) -> None:
        """port: a COM port name ('COM12') or an already-open serial-like object
        (write, read, reset_input_buffer, close)."""
        if isinstance(port, str):
            import serial  # pyserial

            try:
                self.ser = serial.Serial(port, baud, timeout=0.05)
            except serial.SerialException as exc:
                from .choose import port_name

                name = port_name(port)
                if name or "semaphore timeout" in str(exc).lower():
                    # Windows' answer when the Bluetooth device does not respond to the connection
                    raise LinkError(
                        f"{port} ({name or 'Bluetooth'}) did not connect: the adapter is asleep, out of "
                        "range, or connected to another device (a phone app). Start the engine or turn "
                        "the ignition on, press the adapter's button or plug it in again, close other "
                        f"apps using it, then try again. ({exc})") from exc
                raise LinkError(f"cannot open {port}: {exc}") from exc
        else:
            self.ser = port
        self.port_spec = port
        self.verbose = verbose
        self.state: Dict[str, str] = {}
        self.device = ""
        self._init()

    # -- low level ------------------------------------------------------------------------------
    def command(self, cmd: str, wait: float = 3.0) -> List[str]:
        """Send one line, return the reply lines (prompt removed)."""
        if not cmd.strip():
            raise LinkError("empty command refused: the adapter would repeat its last command")
        self.ser.reset_input_buffer()
        self.ser.write((cmd + "\r").encode("ascii"))
        buf = b""
        end = time.monotonic() + wait
        while time.monotonic() < end:
            chunk = self.ser.read(256)
            if chunk:
                buf += chunk
                if buf.rstrip().endswith(b">"):
                    break
        else:
            crash.note("mx", cmd, f"(no prompt within {wait:.1f} s) {buf[-80:]!r}")
            self._interrupt()
            raise LinkError(f"adapter did not finish '{cmd}' within {wait:.1f} s")
        text = buf.decode("ascii", "replace").replace("\n", "\r").rstrip().rstrip(">")
        lines = [ln.strip() for ln in text.split("\r") if ln.strip()]
        if lines and lines[0].replace(" ", "") == cmd.replace(" ", ""):
            lines = lines[1:]  # echo still on (right after ATZ)
        crash.note("mx", cmd, " | ".join(lines))
        if self.verbose:
            print(f"    [mx] {cmd} -> {' | '.join(lines)}")
        return lines

    def _interrupt(self) -> None:
        """Stop whatever the adapter is sending (any character does; it answers STOPPED and a
        prompt), so it is not left streaming bus traffic into the serial link. A space, never a
        carriage return: on an idle ELM327 an empty line repeats the last command (which could be
        a clear from a plan), while a space is ignored."""
        try:
            self.ser.write(b" ")
            end = time.monotonic() + 1.0
            buf = b""
            while time.monotonic() < end and not buf.rstrip().endswith(b">"):
                buf += self.ser.read(256)
            self.ser.reset_input_buffer()
        except Exception:  # noqa: BLE001 - best effort
            pass

    def _set(self, key: str, cmd: str) -> None:
        """Send a setting only when it changes."""
        if cmd == "ATCEA" and self.state.get("no_cea"):
            return  # adapter without extended addressing (ELM327 v1.3a): nothing to turn off
        if self.state.get(key) != cmd:
            lines = self.command(cmd)
            if lines and lines[-1] == "?":
                if cmd.startswith("ATCEA"):
                    self.state["no_cea"] = True
                    if cmd == "ATCEA":
                        return
                    raise LinkError(f"this adapter ({self.device}) has no extended addressing (ATCEA): "
                                    "modules with a sub-address or BMW addresses are out of its reach")
                raise LinkError(f"adapter rejected '{cmd}'")
            self.state[key] = cmd

    def _init(self) -> None:
        self.command("ATZ", wait=5.0)
        for c in ("ATE0", "ATL0", "ATS1", "ATH1", "ATSP6", "ATCAF1", "ATAT0"):
            self.command(c)
        self.state["sp"] = "ATSP6"
        self.state["caf"] = "ATCAF1"
        # Who the adapter is: ATI the ELM327 version it emulates; STN adapters (OBDLink) also answer
        # STI (firmware) and STDI (hardware). Others answer '?' to the ST commands.
        self.identity: Dict[str, str] = {}
        ati = " ".join(self.command("ATI"))
        if ati:
            self.identity["elm"] = ati
        for key, cmd in (("firmware", "STI"), ("hardware", "STDI")):
            try:
                lines = self.command(cmd)
            except LinkError:
                continue
            if lines and lines[-1] not in ("?", "OK", "NO DATA") and "ERROR" not in lines[-1]:
                self.identity[key] = " ".join(lines)
        if isinstance(self.port_spec, str):
            from .choose import port_name

            name = port_name(self.port_spec)
            if name:
                self.identity["paired name"] = name
        self.device = self.identity.get("firmware") or ati
        cea = self.command("ATCEA")     # extended addressing in the adapter (ELM327 v1.4 and later)
        if cea and cea[-1] == "?":
            self.state["no_cea"] = True  # do it here instead: _request_ext_raw
        else:
            self.state["cea"] = "ATCEA"

    # -- extended addressing without ATCEA (OBDLink MX in ELM327 v1.3a mode) -------------------
    def _ext_target(self, addr: Address) -> Optional[Tuple[int, int, int, int]]:
        """(tx id, rx id, target byte, expected first byte of answers) when addr needs extended
        addressing, else None."""
        if addr.scheme == "bmw":
            return 0x6F1, 0x600 + addr.ecu, addr.ecu, 0xF1
        if addr.scheme == "can" and addr.ext >= 0 and not addr.bits29:
            return addr.tx, addr.rx, addr.ext, addr.ext
        return None

    def _monitor(self, rx: int, first: int, seconds: float) -> List[Tuple[int, bytes]]:
        """Listen (ATMA, with the ATCRA filter set) for up to `seconds` without sending anything;
        stop at the first frame from rx that starts with `first`."""
        self.ser.reset_input_buffer()
        self.ser.write(b"ATMA\r")
        buf = b""
        end = time.monotonic() + seconds
        got: List[Tuple[int, bytes]] = []
        while time.monotonic() < end and not got:
            chunk = self.ser.read(256)
            if not chunk:
                continue
            buf += chunk
            *done, buf = buf.replace(b"\n", b"\r").split(b"\r")
            for ln in done:
                got += _frames([ln.decode("ascii", "replace")], rx, first)
        self.ser.write(b" ")                        # any character stops monitoring; never a bare CR (repeats)
        stop_end = time.monotonic() + 2.0
        tail = b""
        while time.monotonic() < stop_end and not tail.rstrip().endswith(b">"):
            tail += self.ser.read(256)
        got += _frames(tail.decode("ascii", "replace").replace(">", "").split("\r"), rx, first)
        return got

    def _request_ext_raw(self, addr: Address, data: bytes, timeout: float) -> bytes:
        """ISO-TP with extended addressing done here, with automatic formatting off: the target
        byte and length go in front, flow control is sent by hand, 'response pending' answers are
        waited out by listening (never by sending the request again)."""
        tx, rx, target, first = self._ext_target(addr)  # type: ignore[misc]
        if len(data) > 6:
            raise LinkError(f"{addr}: requests over 6 bytes need multi-frame transmit, not supported "
                            "on this adapter")
        self._set("sp", "ATSP6")
        self._set("caf", "ATCAF0")
        self._set("sh", f"ATSH{tx:03X}")
        self._set("cra", f"ATCRA{rx:03X}")
        # Short adapter wait: after a first frame the module expects flow control within about a
        # second, and the adapter holds the frame back for this long. Slow answers are caught below
        # by listening instead.
        self._set("st", "ATST19")                     # 100 ms
        frame = bytes([target, len(data)]) + data
        lines = self.command((frame + bytes(8 - len(frame))).hex().upper(), wait=timeout + 3.0)
        _check_errors(lines, addr)
        frames = _frames(lines, rx, first)
        if not frames and timeout > 0.15:
            frames = self._monitor(rx, first, timeout)   # slow module (no 'pending' sent)
        deadline = time.monotonic() + max(timeout, 1.0) + 5.0   # P2* for response pending
        pending = False
        while True:
            if not frames:
                if not pending or time.monotonic() >= deadline:
                    raise NoResponse(f"{addr}: no response")
                frames = self._monitor(rx, first, min(deadline - time.monotonic(), 5.0))
                if not frames:
                    raise NoResponse(f"{addr}: no response")
            f = frames.pop(0)[1]
            pci = f[1] >> 4 if len(f) > 1 else 0xF
            if pci == 0:                              # single frame
                msg = f[2:2 + (f[1] & 0x0F)]
                if _is_pending(msg):
                    pending = True
                    continue
                return msg
            if pci == 1:                              # first frame: send flow control by hand
                total = ((f[1] & 0x0F) << 8) | f[2]
                msg = bytearray(f[3:])
                fc = bytes([target, 0x30, 0x00, 0x05])  # block size 0 (send all), 5 ms apart
                more = self.command((fc + bytes(4)).hex().upper(), wait=timeout + 3.0)
                _check_errors(more, addr)
                cfs = _frames(more, rx, first)
                while len(msg) < total:
                    if not cfs:
                        cfs = self._monitor(rx, first, 1.0)
                        if not cfs:
                            raise NoResponse(f"{addr}: answer stopped after {len(msg)} of {total} bytes")
                    cf = cfs.pop(0)[1]
                    if len(cf) > 1 and cf[1] >> 4 == 2:
                        msg += cf[2:]
                return bytes(msg[:total])
            # anything else (stray consecutive frame): skip it

    def _route(self, addr: Address) -> Optional[int]:
        """Point the adapter at addr. Returns the expected first byte of answers (extended
        addressing) or None."""
        if addr.scheme == "obd":
            bus = self.state.get("bus", "")
            if bus in LEGACY:                        # the protocol's own default header (set by ATD)
                self._set("sp", f"ATSP{bus}")
                return None
            b29 = bus in BITS29 or (not bus and self.state.get("obd_try") == "29")
            if bus in ("8", "9"):
                self._set("sp", "ATSP9" if b29 else "ATSP8")
            else:
                self._set("sp", "ATSP7" if b29 else "ATSP6")
            if b29:                                  # ISO 15765-4 29-bit: 0x18DB33F1, answers 0x18DAF1xx
                self._set("cp", "ATCP18")
                self._set("sh", "ATSHDB33F1")
            else:
                self._set("sh", "ATSH7DF")
            self._set("cea", "ATCEA")
            self._set("cra", "ATCRA")       # default filter: 0x7E8..0x7EF, or 0x18DAF1xx on 29-bit
            self._set("fcsm", "ATFCSM0")    # adapter answers each ECU with its own flow control
            return None
        if addr.scheme == "can" and addr.bits29:
            ext = addr.ext >= 0
            self._set("sp", "ATSP7")                       # ISO 15765-4 CAN 29-bit 500 kbps
            self._set("cp", f"ATCP{addr.tx >> 24:02X}")    # bits 28-24 of the identifier
            self._set("sh", f"ATSH{addr.tx & 0xFFFFFF:06X}")
            self._set("cea", f"ATCEA{addr.ext:02X}" if ext else "ATCEA")
            self._set("cra", f"ATCRA{addr.rx:08X}")
            self._set("fcsh", f"ATFCSH{addr.tx:08X}")
            self._set("fcsd", f"ATFCSD{addr.ext:02X}300000" if ext else "ATFCSD300000")
            self._set("fcsm", "ATFCSM1")
            return addr.ext if ext else None
        self._set("sp", "ATSP6")
        if addr.scheme == "can":
            ext = addr.ext >= 0
            self._set("sh", f"ATSH{addr.tx:03X}")
            self._set("cea", f"ATCEA{addr.ext:02X}" if ext else "ATCEA")
            self._set("cra", f"ATCRA{addr.rx:03X}")
            if not ext and addr.rx == addr.tx + 8:
                self._set("fcsm", "ATFCSM0")   # built-in flow control already goes to rx - 8 = tx
                return None
            self._set("fcsh", f"ATFCSH{addr.tx:03X}")
            self._set("fcsd", f"ATFCSD{addr.ext:02X}300000" if ext else "ATFCSD300000")
            self._set("fcsm", "ATFCSM1")
            return addr.ext if ext else None
        if addr.scheme == "bmw":
            self._set("sh", "ATSH6F1")
            self._set("cea", f"ATCEA{addr.ecu:02X}")
            self._set("cra", f"ATCRA{0x600 + addr.ecu:03X}")
            self._set("fcsh", "ATFCSH6F1")
            self._set("fcsd", f"ATFCSD{addr.ecu:02X}300000")
            self._set("fcsm", "ATFCSM1")
            return 0xF1
        raise LinkError(f"the MX cannot reach address scheme '{addr.scheme}'")

    def _exchange(self, addr: Address, data: bytes, timeout: float) -> Dict[int, List[bytes]]:
        if addr.scheme != "obd":
            return self._exchange_once(addr, data, timeout)
        if "bus" not in self.state and not self.state.get("bus_unknown"):
            return self._detect(addr, data, timeout)
        if self.state.get("bus"):
            return self._exchange_once(addr, data, timeout)
        # The search found nothing earlier (ignition was off?): try CAN 500 kbps, 11-bit (0x7DF)
        # then 29-bit, and stay with the one that answers.
        known = self.state.get("obd_can")
        last: Optional[NoResponse] = None
        for bits in [known] if known else ["11", "29"]:
            self.state["obd_try"] = bits
            try:
                msgs = self._exchange_once(addr, data, timeout)
            except NoResponse as exc:
                last = exc
                continue
            self.state["obd_can"] = bits
            return msgs
        assert last is not None
        raise last

    def _detect(self, addr: Address, data: bytes, timeout: float) -> Dict[int, List[bytes]]:
        """The first generic OBD-II request: the adapter tries CAN 500 kbps 11-bit first and
        searches the other protocols only if that gets no answer (ATSPA6). Then the adapter is
        fixed to the protocol that answered."""
        keep = {k: v for k, v in self.state.items() if k == "no_cea"}
        self.command("ATD")                         # default headers for every protocol
        self.state = dict(keep)
        for c in ("ATE0", "ATL0", "ATS1", "ATH1", "ATCAF1"):
            self.command(c)
        self.state["caf"] = "ATCAF1"
        self._set("st", f"ATST{max(1, min(255, int(timeout * 1000 / 4))):02X}")
        self.command("ATSPA6")
        self.state["sp"] = "ATSPA6"
        # The search is done with 01 00, which every OBD-II vehicle must answer (an older car may
        # not know 09 02, and then the search would fail); the actual request follows.
        lines = self.command("0100", wait=SEARCH_WAIT_S)
        answered = [ln for ln in lines if ln.upper() not in IGNORED_LINES and ln.upper() != "NO DATA"
                    and not ln.upper().startswith("UNABLE TO CONNECT")]
        if not answered:
            self.command("ATSP6")                   # back to the fixed default; search again never
            self.state.update(sp="ATSP6", bus_unknown="1")
            raise NoResponse(f"{addr}: no answer on any OBD-II protocol (ignition off, or not OBD-II)")
        for ln in answered:
            _raise_for(ln, addr)
        dpn = self.command("ATDPN")
        proto = (dpn[-1] if dpn else "").strip().upper().lstrip("A")
        if proto not in PROTOCOLS:
            raise LinkError(f"{addr}: adapter reported protocol '{' '.join(dpn)}'")
        self.command(f"ATSP{proto}")
        self.state.update(sp=f"ATSP{proto}", bus=proto)
        if proto in CAN500:
            self.state["obd_can"] = "29" if proto in BITS29 else "11"
        if self.verbose:
            print(f"    [mx] vehicle bus: {PROTOCOLS[proto]}")
        if data != b"\x01\x00":
            return self._exchange_once(addr, data, timeout)
        return self._parse(addr, answered, None)

    @property
    def adapter(self) -> Optional[Dict[str, str]]:
        return dict(self.identity) or None

    def battery_voltage(self) -> Optional[float]:
        """ATRV: the adapter's own reading of the OBD port supply ("12.2V")."""
        try:
            lines = self.command("ATRV")
        except LinkError:
            return None
        m = re.search(r"(\d+(?:\.\d+)?)\s*V", " ".join(lines), re.I)
        return float(m.group(1)) if m else None

    @property
    def bus(self) -> Optional[Dict[str, Any]]:
        p = self.state.get("bus")
        if p:
            return {"protocol": p, "name": PROTOCOLS.get(p, p), "can500": p in CAN500}
        if self.state.get("can_seen"):
            return {"protocol": "", "name": "CAN 500 kbps (modules answered, generic OBD-II did not)",
                    "can500": True}
        return None

    @property
    def obd_can_ids(self) -> Optional[str]:
        """"11" or "29" once generic OBD-II has answered on CAN 500 kbps, else None."""
        return self.state.get("obd_can")

    def _check_bus(self, addr: Address) -> None:
        bus = self.state.get("bus")
        if addr.scheme != "obd" and bus and bus not in CAN500:
            raise LinkError(f"{addr}: this vehicle's bus is {PROTOCOLS.get(bus, bus)}; OBDMind reaches "
                            "only generic OBD-II (engine and emissions) on it")

    def _exchange_once(self, addr: Address, data: bytes, timeout: float) -> Dict[int, List[bytes]]:
        self._set("caf", "ATCAF1")
        rx_ext = self._route(addr)
        cap = isotp.single_frame_capacity(rx_ext is not None)
        if len(data) > cap:
            raise LinkError(f"request of {len(data)} bytes needs multi-frame transmit, "
                            f"not supported yet on this link (max {cap})")
        self._set("st", f"ATST{max(1, min(255, int(timeout * 1000 / 4))):02X}")
        lines = self.command(data.hex().upper(), wait=timeout + 3.0)
        return self._parse(addr, lines, rx_ext)

    def _parse(self, addr: Address, lines: List[str], rx_ext: Optional[int]) -> Dict[int, List[bytes]]:
        """Answer lines to messages by sender: CAN frames are reassembled (ISO-TP); on the older
        buses each line is '<3 header bytes> <data> <checksum>', the sender being header byte 3."""
        legacy = self.state.get("bus") in LEGACY
        b29 = self.state.get("sp") in ("ATSP7", "ATSP9")
        frames: List[Tuple[int, bytes]] = []
        by_ecu: Dict[int, List[bytes]] = {}
        for ln in lines:
            up = ln.upper()
            if up in IGNORED_LINES or (up.startswith("BUS INIT") and up.endswith("OK")):
                continue
            if up == "NO DATA":
                raise NoResponse(f"{addr}: no response")
            _raise_for(ln, addr)
            parts = up.split()
            try:
                if legacy:                                                # "48 6B 10 41 00 BE 1F B8 10 AA"
                    b = bytes(int(x, 16) for x in parts)
                    if len(b) >= 5:
                        by_ecu.setdefault(b[2], []).append(b[3:-1])
                    continue
                if b29 and len(parts) >= 4:                               # "18 DA F1 10 03 7E 00 ..."
                    can_id, data_parts = int("".join(parts[:4]), 16), parts[4:]
                else:                                                     # "7E8 03 7E 00 ..."
                    can_id, data_parts = int(parts[0], 16), parts[1:]
                frames.append((can_id, bytes(int(b, 16) for b in data_parts)))
            except (ValueError, IndexError):
                continue  # banner or other noise
        if legacy:
            if not by_ecu:
                raise NoResponse(f"{addr}: no response")
            return {ecu: [_merge_legacy(msgs)] for ecu, msgs in by_ecu.items()}
        msgs = isotp.reassemble(frames, rx_ext)
        if not msgs:
            raise NoResponse(f"{addr}: no response")
        return msgs

    # -- Link API -------------------------------------------------------------------------------
    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        self._check_bus(addr)
        if self.state.get("no_cea") and self._ext_target(addr):
            ans = self._request_ext_raw(addr, data, timeout)
            self.state["can_seen"] = "1"
            return ans
        msgs = self._exchange(addr, data, timeout)
        if addr.scheme != "obd":
            self.state["can_seen"] = "1"
        if addr.scheme == "obd":
            can_id = min(msgs)
        else:
            can_id = addr.rx if addr.rx in msgs else min(msgs)
        final = [m for m in msgs[can_id] if not _is_pending(m)]
        if not final:
            raise NoResponse(f"{addr}: only 'response pending' received; retry with a longer timeout")
        return final[-1]

    def request_frames(self, addr: Address, data: bytes, listen: List[int],
                       timeout: float = 1.0) -> List[Tuple[int, bytes]]:
        """Raw frames (automatic formatting off): the request gets its ISO-TP length byte here,
        and the receive filter is widened just enough to pass addr.rx and every ID in listen."""
        self._check_bus(addr)
        if addr.scheme != "can" or addr.bits29 or addr.ext >= 0:
            raise LinkError(f"{addr}: raw frame listening is only done for plain 11-bit addresses")
        if not 0 < len(data) <= 7:
            raise LinkError("raw frame requests must fit one frame (1-7 bytes)")
        self._route(addr)
        ids = [addr.rx] + list(listen)
        mask = 0x7FF
        for i in ids:
            mask &= ~(ids[0] ^ i) & 0x7FF
        self._set("caf", "ATCAF0")
        self.state.pop("cra", None)          # ATCF / ATCM replace the ATCRA filter
        self.command(f"ATCF{ids[0] & mask:03X}")
        self.command(f"ATCM{mask:03X}")
        self._set("st", f"ATST{max(1, min(255, int(timeout * 1000 / 4))):02X}")
        try:
            lines = self.command((bytes([len(data)]) + data).hex().upper(), wait=timeout + 3.0)
        finally:
            self._set("caf", "ATCAF1")
            # Back to automatic receive filtering: on the STN (OBDLink MX) a plain ATCRA after
            # ATCF / ATCM leaves no filter at all, and the next request drowns in bus traffic.
            self.command("ATAR")
            self.state.pop("cra", None)
        frames: List[Tuple[int, bytes]] = []
        for ln in lines:
            up = ln.upper()
            if up in IGNORED_LINES or up == "NO DATA":
                continue
            _raise_for(ln, addr)
            parts = up.split()
            try:
                can_id, payload = int(parts[0], 16), bytes(int(b, 16) for b in parts[1:])
            except (ValueError, IndexError):
                continue
            if can_id in ids:
                frames.append((can_id, payload))
        if not frames:
            raise NoResponse(f"{addr}: no response")
        return frames

    def request_all(self, addr: Address, data: bytes, timeout: float = 1.0) -> Dict[str, bytes]:
        self._check_bus(addr)
        msgs = self._exchange(addr, data, timeout)
        legacy = self.state.get("bus") in LEGACY
        out: Dict[str, bytes] = {}
        for can_id, lst in sorted(msgs.items()):
            final = [m for m in lst if not _is_pending(m)]
            if final:
                out[f"ecu:{can_id:02X}" if legacy else f"can:{can_id:03X}"] = final[-1]
        return out

    def close(self) -> None:
        self._interrupt()
        try:
            self.ser.close()
        except Exception:  # noqa: BLE001 - closing must not raise
            pass
