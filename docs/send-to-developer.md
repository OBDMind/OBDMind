# Sending files to the developer

Three kinds of file help improve OBDMind. Each is **one zip** in `my-data/to-send/`, made for
email: send it to **endurodave.dev@gmail.com**.

| File | Made by | Helps with |
|---|---|---|
| `obdmind-crash-<time>.zip` | OBDMind, automatically, when it fails | fixing a bug |
| `obdmind-vehicle-<time>.zip` | you: `obdmind share vehicle` | naming and covering your vehicle's modules in the shipped profiles |
| `obdmind-recipe-<time>.zip` | you: `obdmind share recipe` | adding a code clear or service reset you got working, so others get it |

The rules are the same for all three:

- **Nothing is sent automatically.** The zip stays on your computer until you email it. On
  Windows, File Explorer opens with the file selected, ready to drag into an email.
- **Every zip has a `README.txt`** listing what it holds, and the screen shows the same list.
- **Cleaned before writing:** every VIN is cut to its first 11 characters (make, model, year,
  plant; the serial number is hidden), the home folder path (`C:\Users\<name>`) becomes `~`, and
  your user name becomes `user`. No other file from your computer is included: no reports,
  recordings or audit log. Open the zip to check; it is plain text.
- **Vehicle and recipe zips are shared under CC0.** The vehicle profiles are public domain
  (CC0 1.0), so the README says that by sending it you agree that what it shows about the vehicle
  may be added to them.

`my-data/` is in the OBDMind folder when running from it, otherwise `~/.obdmind/my-data/`
([Where files go](getting-started.md#where-files-go)).

## Crash report

When OBDMind itself fails (a bug in OBDMind, not an error answer from the vehicle or the
adapter), it stops with this message and saves the zip:

```
OBDMind stopped: something went wrong inside OBDMind. This is a bug in OBDMind,
not a problem with your vehicle or adapter.

A crash report was saved as one file:
  C:\...\OBDMind\my-data\to-send\obdmind-crash-20261205-085444.zip

To get it fixed, email that file to endurodave.dev@gmail.com, with a line about what you were
doing. Nothing has been sent: you decide.
```

In the OBDMind window, an unexpected error is shown in the window with the same message.

| File in the zip | What |
|---|---|
| `crash.txt` | the error and where in OBDMind it happened; OBDMind, Python and operating system versions; the command you ran |
| `adapter.txt` | the adapter's identity as it reports it (e.g. "OBDLink MX BT r2.2", firmware "STN1151 v4.0.2", "ELM327 v1.3a"), the connection (Bluetooth, USB, ENET, simulator), its port and paired Bluetooth name, the vehicle bus found |
| `traffic.txt` | the last 400 messages between OBDMind and the adapter: the vehicle's answers, such as module part numbers, trouble codes and readings. Answers to VIN reads are removed |

## Vehicle scan

When your vehicle has no profile, or modules show as `module-<address>` ("function not
identified yet"), a scan of it helps name them for everyone.

1. Scan the vehicle: in the window, Read codes with **Unknown vehicle: try every address** ticked,
   or `obdmind --link mx:auto scan`. It writes a capture and a
   draft profile (read only; nothing is changed on the vehicle).
2. Make the zip: in the window, **Send to developer**, or `obdmind share vehicle --note "..."`. The note is
   optional: anything you know, e.g. "2019 Silverado 1500, 5.3 L, module 254 is the radio".
3. Email the zip.

| File in the zip | What |
|---|---|
| `capture/<name>.json` | what the scan saw: make, model and year, each module's address, identification (part numbers, software versions) and trouble codes, the standard OBD-II data, the adapter's name and versions |
| `profile/<id>.yaml` | the draft profile written from that scan, with your edits if you made any |
| `note.txt` | your note, if you wrote one |

`obdmind share vehicle <capture>` shares a particular capture (a file, or a name in
`my-data/captures/`) instead of the newest scan.

## Recipe that was tried

A recipe is the list of requests that clears a module's codes or resets a service reminder.
When a vehicle has none yet, someone who works it out (in their own profile, see
[Vehicle profiles](profiles.md) and `profiles/README.md`) can try it as a plan; if the vehicle
accepts it, sending the result lets it ship for every owner of that model.

1. Write the recipe in your own profile in `~/.obdmind/profiles/` (for example a model profile
   that `extends` the family and adds `clear_request` to a module, or a `service.reset`).
2. Make the plan and run it, as for any change: `obdmind clear --modules <name>` or
   `obdmind service plan ...`, then `obdmind --link mx:auto plan run` (you type `yes`).
   The plan file keeps every step's answer.
3. Check the vehicle: is the code gone, did the service light go off?
4. Make the zip: in the window, **Send to developer**, then the recipe, or
   `obdmind share recipe --note "what happened"`. After a
   recipe that was not confirmed before runs without an error, `plan run` reminds you of this
   command.
5. Email the zip.

Failed attempts are worth sending too: a module that refuses a request (its answer is in the
result) tells what does not work.

| File in the zip | What |
|---|---|
| `result.txt` | the plan (every request sent, to which module) and the vehicle's answer to each step |
| `plan.json` | the same, as data |
| `profile/<id>.yaml` | your own profile(s) the recipe came from; shipped profiles are not included |
| `note.txt` | your note: what happened on the vehicle |

`obdmind share recipe <plan id>` shares a particular plan instead of the newest one run. Plans run
before plans kept their answers are found in the audit log.

## For developers

- `src/obdmind/share.py`: `vehicle()`, `recipe()`, `scrub()`, `write_zip()`; `crash.py` uses the
  same zip and cleaning. `DEV_EMAIL` is defined there once.
- Crash traffic is kept in memory only (`crash.TRAFFIC`). `ElmLink.command()` keeps every raw
  command and answer (AT and ST commands included); `GuardedLink` keeps request and answer bytes
  for links that keep no raw traffic of their own (ENET, simulator). A request is a VIN read when
  it starts with `09 02`, `22 F1 90` or `1A 90`; its answer is never stored.
- `cli.main()` and the window (`ui/app`) treat the errors OBDMind expects (`ObdMindError`, missing files, bad
  input) as messages; any other exception is a bug and gets a crash report (exit code 2). The
  MCP server does not write them: an exception in a tool goes back to the agent as an error.
- `Plan` keeps `profile` (the profile the recipe came from), `results` and `ran_at` once run.
- `OBDMIND_NO_EXPLORER=1` stops File Explorer from opening (tests set it).

### Using what people send

- **Crash:** reproduce with the traffic. A fake adapter in `tests/test_elm.py` that answers like
  `traffic.txt` is usually the test.
- **Vehicle:** compare the capture with the shipped profile for that make. Name modules only from
  what is observed (a module's own ECU name in mode 09, identification texts, the owner's note);
  part numbers looked up in public catalogs are marked "not confirmed". Write it in our own words
  (profiles are CC0) and add the model profile, as for `profiles/gm/chevrolet-corvette-c7.yaml`.
- **Recipe:** move the recipe into the family or model profile, and list the vehicle under
  `tested_on` (service reset) or `clear_tested_on` (code clear), with the date. Remove the
  person's notes that name them.
