# The OBDMind window

Buttons instead of typed commands: connect, read and clear codes, scan an unknown vehicle, reset
the service reminder, record sensors, send files to the developer.

**Windows:** double-click **`obdmind.bat`** in the OBDMind folder. Or type `obdmind ui` in a
Command Prompt there.

**macOS and Linux:** `obdmind ui`.

`install.bat` includes the window. Installed by hand: `pip install -e ".[ui]"` (it adds
[pywebview](https://pywebview.flowrl.com/), which shows the page with the system's own web engine:
Edge WebView2 on Windows, WebKit on macOS, GTK or Qt on Linux).

## Using it

1. **Vehicle:** pick the adapter (OBD adapters are listed first, then the other serial ports, then
   two simulated vehicles) and press **Connect**. OBDMind reads the battery voltage and the VIN, and
   picks the vehicle's profile when there is one.
2. **Read codes:** reads every module and shows the report in the window: the same page as
   `obdmind report`, with every code explained. **Save report…** keeps it as an HTML file.
   **Unknown vehicle: try every address** scans instead of using the profile's list of modules
   (as `obdmind scan`; ticked by itself when no profile matches). It is slower, finds modules no
   profile lists, and saves a scan you can send to the developer.
3. **Clear codes:** **Prepare** makes the plan and shows each request it would send. Nothing is sent
   yet. With a profile, **What to clear** lists the generic OBD-II clear and each module: untick
   some and **Update the plan**. **Clear codes…** opens the confirmation: the exact requests again,
   and a box where you type `yes`. Only then is it sent, and the window shows each module's answer.
   Then read the codes again.
4. **Service reminder:** for vehicles whose profile has a reset recipe. It shows the service values
   the vehicle has now, then asks for the new ones (the next service date, a year from today to
   start with, and the distance). **Prepare** makes the plan, **Reset…** asks for `yes`, and **Read
   the values again** shows what the vehicle took. Other vehicles: the page says so and lists the
   vehicles with a recipe.
5. **Send to developer:** a zip of the newest vehicle scan, or of a recipe you ran (a clear or a
   reset), with an optional note. OBDMind only makes the file and shows where it is; you email it
   ([Sending files to the developer](send-to-developer.md)).
6. **Record sensors:** the sensors this vehicle supports, the basic set ticked. Choose how long (or
   until you press Stop) and press **Start**. The file goes to `my-data/logs/` (see
   [Recording sensors](logging.md)); **Show the file** opens its folder.

**Settings:** the units (US or metric) for reports, recordings and the service values. The
choice is saved (`~/.obdmind/settings.json`) and every `obdmind` command uses it too; `--units` on
a command, or the `OBDMIND_UNITS` variable, still wins there. **Open the my-data folder** shows
your reports, recordings and sensor logs.

**Connect your AI** says what is coming: your own AI app (Claude, Copilot, a local model, ...)
connected once from this page, reading the vehicle and preparing changes, with only you able to
send one ([the plan](ui_plan.md#ai-control)).

One thing runs at a time: the adapter is one line, so reading waits while a recording runs.

To try the service reset without a vehicle: connect to the simulated BMW motorcycle. It keeps
what is written, so reading the values again shows the new date and distance.

Not in the window yet: letting your AI app control it ([the plan](ui_plan.md)).

## In the browser instead

`obdmind ui --browser` (or a system without pywebview) opens the same page in the default browser,
served by OBDMind on this computer only. Keep the console window open while you use it; Ctrl+C
there stops it.

## Safety

The window follows the same rules as the command line ([Safety and plans](safety.md)):

- Reading never needs a confirmation. Clearing goes through a plan, and the plan is sent only
  after you type `yes` in the window's confirmation.
- The window runs only plans it has shown itself, once each. Plans made elsewhere (an AI agent, the
  command line) still run with `obdmind plan run`.
- Every request goes through `GuardedLink`, and every sent change is in the audit log, with
  "(obdmind ui)" as how it was approved.
- In the browser, the page talks to OBDMind on `127.0.0.1` only, with a random key that only that
  page has; calls from other web pages are refused.

## For developers

| File | |
|---|---|
| `src/obdmind/ui/app/__init__.py` | `Api`: what the page can call (connect, read, clear plan and run, record, ...), one operation at a time; `run()` opens the window |
| `src/obdmind/ui/app/page.html` | the page: HTML, CSS and plain JavaScript, no build step |
| `src/obdmind/ui/app/server.py` | the browser fallback: page and calls on `127.0.0.1`, token, Host and Origin checks |
| `tests/test_ui_app.py` | `Api` on the simulator: read, scan, clear (modules, confirmation), service reset, sharing, recording; the server's refusals |

The page reaches Python three ways: pywebview's bridge (`window.pywebview.api`), the browser
server (`POST /api/<name>`), or, when `page.html` is opened as a plain file, a stand-in with sample
answers, to check the look without Python. A new action is a method on `Api`, its name in
`METHODS`, and a panel in the page. Like every UI, `Api` uses `api.Session` and never protocols or
links.
