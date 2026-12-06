# Adapters and protocols

All links offer one interface (`src/obdmind/links/base.py`): send one diagnostic request to one
module and return the answer. Framing (ISO-TP, HSFZ, DoIP) stays inside the link, so everything
above it works the same over any adapter.

## Addresses

| Form | Meaning |
|---|---|
| `obd` | generic OBD-II (functional request, all emissions ECUs) |
| `can:7E0` | 11-bit CAN, answer on request + 8 (0x7E8) |
| `can:7E0/7E8` | explicit answer id (GM 0x241 answers on 0x641, VW 0x710 on 0x77A, ...) |
| `can:750.0F` | sub-address 0x0F behind a gateway (Toyota style extended addressing) |
| `can:18DA30F1` | 29-bit CAN |
| `bmw:12` | BMW logical address (D-CAN extended addressing, or ENET) |

## OBDLink MX and ELM327 / STN adapters (`mx:`, `elm:`)

`src/obdmind/links/elm.py`. Uses the ELM327 AT command set; STN extensions when present.

- **Normal CAN:** headers and receive filters set per module, ISO-TP done by the adapter.
- **Extended addressing (BMW D-CAN, Toyota sub-addresses):** some adapters, including the MX in
  its ELM327 v1.3a mode, have no `ATCEA`. OBDMind detects that at start and does the extended
  addressing itself: CAN auto-formatting off, target byte plus ISO-TP PCI in each frame, its own
  flow control (`<target> 30 00 05`), and listening (`ATMA`) when a module answers
  "response pending" (`7F xx 78`).
- **Raw frames:** `request_frames` sends one frame and collects the answer frames on any IDs;
  GMLAN uses it because codes come back as unacknowledged frames on 0x5xx.
- **Finding the bus:** the first generic OBD-II request is sent with `ATSPA6` (try CAN 11-bit
  500 kbps first, else let the adapter search every protocol) and `01 00`, which every OBD-II
  vehicle answers. `ATDPN` gives the protocol found and the adapter is then fixed to it. OBDMind
  itself never tries another bus speed. On CAN 500 kbps everything works; on J1850, ISO 9141,
  KWP2000 (K-line) and CAN 250 kbps only generic OBD-II is used and no module search is made.
  Answers on the older buses are `<3 header bytes> <data> <checksum>` per line; multi-line code
  and VIN answers are joined into the CAN form. `link.bus` reports what was found; the report
  and `obdmind identify` show it.
- **Bus errors:** `CAN ERROR`, `BUS ERROR`, `BUS BUSY` raise `BusError`; a scan stops at the
  first one and sends nothing more.

## BMW ENET (`enet:`)

`src/obdmind/links/enet.py`. Ethernet from the OBD socket (pins 3/11 RX, 12/13 TX, 8 activation).

- **HSFZ** (TCP 6801, discovery on UDP 6811) for BMW F-series cars and motorcycles.
- **DoIP** (ISO 13400, TCP 13400) for newer G-series: `enet:<ip>:doip`.
- `obdmind enet-discover` finds the vehicle.

Tested only against a simulated gateway so far.

## Simulator (`sim:`)

`src/obdmind/links/sim.py`. Built-in vehicles in `src/obdmind/scenarios/*.yaml` (`demo`,
`gmc-demo`, `motorrad-demo`), or a recording made with `--record`. Scenario modules map request
hex to answer hex, or to a list of raw frames (`"541: 81 B1 09 00 19 ..."`). Top-level options:
`vin`, `announce_vin` (the ENET gateway's announcement), `battery_v`, and `remember_writes: true`
(a write, `2E`, to an identifier the module can read is accepted with any value and read back
afterwards; `motorrad-demo` uses it so the service reset can be tried with any date).

## Protocols

| | File | |
|---|---|---|
| OBD-II (SAE J1979) | `protocols/obd2.py` | modes 01-0A, VIN, codes |
| UDS (ISO 14229) | `protocols/uds.py` | `19 02` codes with status mask 0x2D (only fault bits), `19 04/06` details, `22` reads, `14 FF FF FF` clear |
| KWP2000 (ISO 14230) | `protocols/uds.py` | `18` codes (tries `18 02 FF 00`, `18 02 FF FF`, `18 00 FF 00`), `1A` identification, `14` clear |
| GMLAN (GM Global A) | `protocols/gmlan.py` | `1A` identification (part numbers), `A9 81 12` codes, `04` clear |
| ISO-TP (ISO 15765-2) | `protocols/isotp.py` | segmentation for links that need it |
| Trouble codes | `protocols/dtc.py` | parse and format SAE and manufacturer codes |

`read_module_dtcs` with protocol `auto` tries UDS, then KWP2000, then GMLAN.

## Scan address ranges

`obdmind scan` picks ranges from the make (`src/obdmind/discovery.py`):

| Range | Requests | Answers | Makes |
|---|---|---|---|
| standard | 0x700-0x7F7 | request + 8 | all |
| GM | 0x240-0x25F (GMLAN diagnostic requests) | request + 0x400 | GM |
| Chrysler | 0x740-0x7BF | request - 0x280 | Chrysler, Jeep, Ram |
| VW group | 0x700-0x795 | request + 0x6A | VW, Audi, Seat, Skoda |
| 29-bit | 18DAxxF1 | 18DAF1xx | Honda, Hyundai/Kia, VW, PSA, MG, Tesla, Rivian |
| BMW | logical 0x00-0xFF | 0x600 + address | BMW |

Ranges are searched only on CAN at 500 kbps. Each address gets a TesterPresent; modules that
ignore it are tried with a read. Addresses known
from profiles of the make are always tried, and modules seen on this car before get a longer,
repeated try.
