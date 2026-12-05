# Vehicle notes

What was learned on real vehicles, so the next person does not have to find it again. All runs
below used an OBDLink MX (STN1151, ELM327 v1.3a mode, no `ATCEA`).

## BMW Z4 E89 (2015, N20)

- D-CAN on OBD pins 6/14, 500 kbps, BMW extended addressing: requests on 0x6F1 with the module
  address as first byte, answers on 0x600 + address.
- 23 modules answer, all KWP2000, all accept `18 02 FF FF` for codes. Several ignore
  TesterPresent; a `1A 80` read finds them.
- The transmission (address 0x18) goes silent for about 5-9 s after any generic OBD-II request,
  and answers normally otherwise (after a "response pending"). `obdmind dtc` therefore reads the
  profile's modules first, generic OBD-II last, and retries silent modules after 10 s.
- Clearing codes on the engine (DME, 0x12): `14 FF FF`, answer `54 FF FF`. Confirmed.
- Service reminder (condition-based service) not known yet.
- Profile: `profiles/bmw/z4-e89.yaml`.

## Chevrolet Corvette C7 (2018)

- GM Global A (GMLAN) on 11-bit CAN, 500 kbps. Modules on 0x241-0x25F answer on request
  + 0x400; the engine on 0x7E0, plus 0x7E3.
- TesterPresent is a single byte `3E` (`3E 00` is refused). UDS `19` is not supported.
- Identification: `1A` with identifiers C0-CC, DB, DC; part numbers are 4-byte numbers.
- Codes: `A9 81 12`. Answers arrive as unacknowledged frames on 0x500 + the module's low byte
  (0x541 for 0x241): `81 <code hi> <code lo> <failure type> <status>`, ending with
  `81 00 00 00 xx`. Some modules first answer "response pending".
- Clear: `04`, answer `44`. Confirmed.
- Reading those frames sets the OBDLink MX's raw filter (`ATCF` / `ATCM`). Afterwards a plain
  `ATCRA` left the MX with no filter at all: the next generic OBD-II request (`0101`) returned a
  stream of unrelated bus frames and never finished, so every generic read after the GM modules
  came back empty, and the MX stayed stuck after the program ended until unplugged. `ATAR` after
  each raw-frame read restores automatic filtering (`elm.py`, test `FakeFloodMx`).
- Profile: `profiles/gm/chevrolet-corvette-c7.yaml`.

## Audi A5 (2018, VW group MLB)

- 11-bit CAN; modules on 0x700-0x795 answer on request + 0x6A.
- 24 modules, UDS. Reading codes with status mask `FF` lists hundreds of entries that are not
  faults (status 0x10, 0x40); OBDMind asks with mask 0x2D and drops entries without a fault bit.
- Some modules sleep shortly after the ignition changes; a repeated scan finds them.

## BMW R 1250 GS Adventure (2024)

- The 16-pin socket has CAN on pins 6/14 (500 kbps) with one broadcast frame (0x130) and no
  diagnostic answers on CAN or K-line.
- Its fitted pins (3, 4, 5, 6, 8, 11, 12, 13, 14, 16) are BMW's ENET layout: diagnostics run
  over Ethernet, which a CAN adapter cannot reach. That is why OBDMind has an ENET link. Not
  yet tried on the bike.
