# my-data

Everything OBDMind writes for you, in one place. Everything here except this file is gitignored.

| Folder | What | Share it? |
|---|---|---|
| `reports/` | HTML reports from `obdmind report` (VIN serial hidden) | yours; fine to show someone |
| `captures/` | what each scan and report read saw (JSON, VIN serial hidden), to compare later reads | yours |
| `logs/` | sensor recordings from `obdmind log` (CSV with time stamps) | yours |
| `recordings/` | `--record` files: every exchange, for replaying without the vehicle | **never**: they keep the full VIN |
| `to-send/` | zips made to be emailed to the developer: crash reports, vehicle scans, recipes that were tried | yes: that is what they are for |

Everything in `to-send/` is already cleaned (VIN serial hidden, no user name) and has a
`README.txt` inside saying what it holds. To send: email the file to endurodave.dev@gmail.com.
Making them is explained in `docs/send-to-developer.md`.

When obdmind runs from this folder, it writes here. An installed copy writes to
`~/.obdmind/my-data/`; `OBDMIND_MY_DATA` chooses another place. Plans, your own profiles and the
audit log stay in `~/.obdmind/`.
