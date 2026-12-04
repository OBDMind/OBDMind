"""ELM327 / STN11xx link: OBDLink MX (Bluetooth, shows up as a COM port), OBDLink SX/EX/LX and
other ELM327-compatible adapters.

The adapter does the CAN work: it adds the ISO-TP header on transmit and sends flow control on
receive. We turn headers on (ATH1, ATS1) so every received frame is printed with its CAN ID, then
rebuild messages ourselves (protocols.isotp). That works the same for normal addressing (0x7E0)
and BMW D-CAN extended addressing (TX 0x6F1 with the ECU address as the first data byte).

Commands used (ELM327 datasheet, STN1100 family reference):
  ATZ reset, ATE0 echo off, ATL0 linefeeds off, ATS1 spaces on, ATH1 headers on, ATSP6 / ATSP7
  ISO 15765-4 CAN 11-bit / 29-bit 500 kbps, ATCP priority bits of a 29-bit identifier, ATCAF1 automatic formatting, ATAT0 adaptive timing off, ATST hh timeout
  (hh * 4 ms), ATSH header, ATCRA receive filter, ATCEA extended address, ATFCSH/ATFCSD/ATFCSM
  custom flow-control frame.

Limits of this first version: requests up to one CAN frame (7 bytes, 6 with
extended addressing). Longer writes need manual ISO-TP transmit (planned).
"""

from __future__ import annotations

import time
from typing import Any, Dict, List, Optional, Tuple

from ..errors import LinkError, NoResponse
from ..protocols import isotp
from .base import Address, Link

ERROR_REPLIES = ("CAN ERROR", "BUS ERROR", "BUS BUSY", "UNABLE TO CONNECT", "BUFFER FULL", "STOPPED",
                 "DATA ERROR", "FB ERROR", "LV RESET", "ACT ALERT", "ERR")
IGNORED_LINES = ("SEARCHING...", "BUS INIT: ...OK", "OK")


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
        up = ln.upper()
        if up == "?" or any(up.startswith(e) for e in ERROR_REPLIES):
            raise LinkError(f"{addr}: adapter reported '{ln}'")


class ElmLink(Link):
    name = "mx"
    schemes = frozenset({"obd", "can", "bmw"})

    def __init__(self, port: Any, baud: int = 115200, verbose: bool = False) -> None:
        """port: a COM port name ('COM12') or an already-open serial-like object
        (write, read, reset_input_buffer, close)."""
        if isinstance(port, str):
            import serial  # pyserial

            try:
                self.ser = serial.Serial(port, baud, timeout=0.05)
            except serial.SerialException as exc:
                raise LinkError(f"cannot open {port}: {exc}") from exc
        else:
            self.ser = port
        self.verbose = verbose
        self.state: Dict[str, str] = {}
        self.device = ""
        self._init()

    # -- low level ------------------------------------------------------------------------------
    def command(self, cmd: str, wait: float = 3.0) -> List[str]:
        """Send one line, return the reply lines (prompt removed)."""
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
            raise LinkError(f"adapter did not finish '{cmd}' within {wait:.1f} s")
        text = buf.decode("ascii", "replace").replace("\n", "\r").rstrip().rstrip(">")
        lines = [ln.strip() for ln in text.split("\r") if ln.strip()]
        if lines and lines[0].replace(" ", "") == cmd.replace(" ", ""):
            lines = lines[1:]  # echo still on (right after ATZ)
        if self.verbose:
            print(f"    [mx] {cmd} -> {' | '.join(lines)}")
        return lines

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
        self.device = " ".join(self.command("ATI"))
        try:
            sti = self.command("STI")
            if sti and sti[-1] != "?":
                self.device = " ".join(sti)
        except LinkError:
            pass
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
        self.ser.write(b"\r")                       # any character stops monitoring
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
            if self.state.get("obd_try") == "29":     # ISO 15765-4 29-bit: 0x18DB33F1, answers 0x18DAF1xx
                self._set("sp", "ATSP7")
                self._set("cp", "ATCP18")
                self._set("sh", "ATSHDB33F1")
            else:
                self._set("sp", "ATSP6")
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
        # Generic OBD-II: 11-bit (0x7DF) on most vehicles, 29-bit only on some (GM heavy-duty trucks).
        # Until one has answered, try both; then stay with the one that did.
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

    @property
    def obd_can_ids(self) -> Optional[str]:
        """"11" or "29" once a generic OBD-II request has been answered, else None."""
        return self.state.get("obd_can")

    def _exchange_once(self, addr: Address, data: bytes, timeout: float) -> Dict[int, List[bytes]]:
        self._set("caf", "ATCAF1")
        rx_ext = self._route(addr)
        cap = isotp.single_frame_capacity(rx_ext is not None)
        if len(data) > cap:
            raise LinkError(f"request of {len(data)} bytes needs multi-frame transmit, "
                            f"not supported yet on this link (max {cap})")
        self._set("st", f"ATST{max(1, min(255, int(timeout * 1000 / 4))):02X}")
        lines = self.command(data.hex().upper(), wait=timeout + 3.0)
        frames: List[Tuple[int, bytes]] = []
        for ln in lines:
            up = ln.upper()
            if up in IGNORED_LINES:
                continue
            if up == "NO DATA":
                raise NoResponse(f"{addr}: no response")
            if up == "?" or any(up.startswith(e) for e in ERROR_REPLIES):
                raise LinkError(f"{addr}: adapter reported '{ln}'")
            parts = up.split()
            try:
                if self.state.get("sp") == "ATSP7" and len(parts) >= 4:   # "18 DA F1 10 03 7E 00 ..."
                    can_id, data_parts = int("".join(parts[:4]), 16), parts[4:]
                else:                                                     # "7E8 03 7E 00 ..."
                    can_id, data_parts = int(parts[0], 16), parts[1:]
                frames.append((can_id, bytes(int(b, 16) for b in data_parts)))
            except (ValueError, IndexError):
                continue  # banner or other noise
        msgs = isotp.reassemble(frames, rx_ext)
        if not msgs:
            raise NoResponse(f"{addr}: no response")
        return msgs

    # -- Link API -------------------------------------------------------------------------------
    def request(self, addr: Address, data: bytes, timeout: float = 1.0) -> bytes:
        if self.state.get("no_cea") and self._ext_target(addr):
            return self._request_ext_raw(addr, data, timeout)
        msgs = self._exchange(addr, data, timeout)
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
        frames: List[Tuple[int, bytes]] = []
        for ln in lines:
            up = ln.upper()
            if up in IGNORED_LINES or up == "NO DATA":
                continue
            if up == "?" or any(up.startswith(e) for e in ERROR_REPLIES):
                raise LinkError(f"{addr}: adapter reported '{ln}'")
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
        msgs = self._exchange(addr, data, timeout)
        out: Dict[str, bytes] = {}
        for can_id, lst in sorted(msgs.items()):
            final = [m for m in lst if not _is_pending(m)]
            if final:
                out[f"can:{can_id:03X}"] = final[-1]
        return out

    def close(self) -> None:
        try:
            self.ser.close()
        except Exception:  # noqa: BLE001 - closing must not raise
            pass
