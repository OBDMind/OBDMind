"""ISO 15765-2 (ISO-TP) reassembly of received CAN frames into diagnostic messages.

Adapters such as the OBDLink MX send flow control themselves and print every received frame;
this module turns those frames back into whole messages.
"""

from __future__ import annotations

from typing import Dict, Iterable, List, Optional, Tuple


def reassemble(frames: Iterable[Tuple[int, bytes]], rx_ext: Optional[int] = None) -> Dict[int, List[bytes]]:
    """Group frames by CAN ID and rebuild every message each sender sent, in order.

    frames: (can_id, data) pairs as received.
    rx_ext: with extended addressing (BMW D-CAN) the first data byte is an address (0xF1); it is
            checked and removed before the PCI byte.
    """
    out: Dict[int, List[bytes]] = {}
    partial: Dict[int, Tuple[int, bytearray, int]] = {}  # id -> (total, buffer, next sequence)
    for can_id, data in frames:
        if rx_ext is not None:
            if not data or data[0] != rx_ext:
                continue
            data = data[1:]
        if not data:
            continue
        kind = data[0] >> 4
        if kind == 0x0:  # single frame
            n = data[0] & 0x0F
            if n == 0 and len(data) > 1:  # CAN-FD style escape length
                n, body = data[1], data[2:]
            else:
                body = data[1:]
            out.setdefault(can_id, []).append(bytes(body[:n]))
        elif kind == 0x1:  # first frame
            total = ((data[0] & 0x0F) << 8) | data[1]
            partial[can_id] = (total, bytearray(data[2:]), 1)
        elif kind == 0x2 and can_id in partial:  # consecutive frame
            total, buf, seq = partial[can_id]
            if (data[0] & 0x0F) != (seq & 0x0F):
                del partial[can_id]  # lost a frame: drop the message
                continue
            buf.extend(data[1:])
            if len(buf) >= total:
                out.setdefault(can_id, []).append(bytes(buf[:total]))
                del partial[can_id]
            else:
                partial[can_id] = (total, buf, seq + 1)
        # 0x3 = flow control from the other side: ignore
    return out


def single_frame_capacity(extended: bool) -> int:
    """Payload bytes that fit in one classic CAN single frame."""
    return 6 if extended else 7
