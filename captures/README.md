# captures

Local place for what OBDMind saw on a vehicle: every `obdmind scan` and every report read saves
one JSON file here. Everything here except this file is gitignored: captures name the vehicle and
part of its VIN (the serial part is hidden unless you ask for it).

When obdmind runs from this checkout, captures land here. An installed copy writes to
`~/.obdmind/captures/`; `OBDMIND_CAPTURES` chooses another place. To help add a vehicle to
OBDMind, a capture is the file to share (see profiles/README.md).
