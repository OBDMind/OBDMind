"""The menu: OBDMind without typing commands. Started by running `obdmind` with nothing after it (or
double-clicking obdmind.bat), or `obdmind menu`.

Each choice runs the same code as the matching command (report, scan, plan run), so the menu adds
no new way to change a vehicle: clearing codes and resetting a service reminder still show the plan
and need a person to type `yes`.
"""

from __future__ import annotations

import datetime
import sys
from typing import Any, Callable, Dict, List, Optional

from . import cli, profiles, units
from .errors import ObdMindError

Ask = Callable[[str], str]

ACTIONS = [
    ("1", "Read trouble codes (report in your browser)"),
    ("2", "Clear engine trouble codes (generic OBD-II, any vehicle)"),
    ("3", "Reset the service reminder"),
    ("4", "Scan an unknown vehicle (find every module)"),
    ("5", "Try the demo vehicle (no adapter needed)"),
    ("6", "Choose another adapter"),
    ("7", "Send to the developer: a vehicle scan, or a recipe that worked"),
    ("8", "Record sensors to a CSV file (engine speed, temperatures, ...)"),
    ("0", "Quit"),
]


class Menu:
    def __init__(self, link: Optional[str] = None, ask: Ask = input,
                 say: Callable[[str], None] = print,
                 run: Callable[[List[str]], int] = cli.main) -> None:
        self.link = link
        self.ask = ask
        self.say = say
        self.run = run                     # the command line, given argument lists
        self.vehicle = ""

    # -- the loop ---------------------------------------------------------------------------------
    def loop(self) -> int:
        self.say("OBDMind")
        while True:
            self.say("")
            self.say(f"  Adapter: {self.link or 'not chosen yet'}")
            if self.vehicle:
                self.say(f"  Vehicle: {self.vehicle}")
            self.say("")
            for key, label in ACTIONS:
                self.say(f"  {key}. {label}")
            try:
                choice = self.ask("Choose a number: ").strip()
            except (EOFError, KeyboardInterrupt):
                return 0
            if choice == "0":
                return 0
            action = {"1": self.read, "2": self.clear, "3": self.service, "4": self.scan,
                      "5": self.demo, "6": self.choose_adapter, "7": self.share,
                      "8": self.log}.get(choice)
            if not action:
                self.say("Type one of the numbers shown.")
                continue
            try:
                action()
            except KeyboardInterrupt:
                self.say("\nStopped.")
            except (ObdMindError, OSError, ValueError, KeyError) as exc:
                self.say(f"Error: {exc}")
            except SystemExit as exc:      # a command that stops with a message
                if exc.code not in (None, 0):
                    self.say(str(exc.code))
            except Exception as exc:  # noqa: BLE001 - a bug in OBDMind: keep what is needed to fix it
                from . import crash

                crash.handle(exc, [f"(menu {choice})"], say=self.say)
            if choice != "6":
                self.pause()

    def pause(self) -> None:
        try:
            self.ask("\nPress Enter for the menu ")
        except (EOFError, KeyboardInterrupt):
            pass

    # -- actions ----------------------------------------------------------------------------------
    def choose_adapter(self) -> bool:
        from .links import choose

        self.say("Looking for adapters ...")
        spec = choose.ask(choose.candidates(), read=self.ask, write=self.say)
        if spec:
            self.link, self.vehicle = spec, ""
        return bool(spec)

    def _need_link(self) -> bool:
        return bool(self.link) or self.choose_adapter()

    def read(self) -> None:
        if self._need_link():
            self.run(["--link", self.link, "report"])

    def scan(self) -> None:
        if self._need_link():
            self.run(["--link", self.link, "scan"])

    def demo(self) -> None:
        self.run(["--link", "sim:demo", "report"])

    def log(self) -> None:
        """Record sensors to a CSV file in my-data/logs (read-only)."""
        if not self._need_link():
            return
        while True:
            names = self.ask("Sensors: Enter for the basic set, names like rpm,speed,coolant, "
                             "'all', or 'list' to see them: ").strip()
            if names.lower() != "list":
                break
            self.run(["--link", self.link, "log", "--list"])
        how_long = self.ask("How long? e.g. 30s, 10m, 1h (Enter: until Ctrl+C): ").strip()
        argv = ["--link", self.link, "log"] + ([names] if names else [])
        self.run(argv + (["--for", how_long] if how_long else []))

    def share(self) -> None:
        """Make one zip in my-data/to-send for the person to email; nothing is sent."""
        self.say("What would you like to send?")
        self.say("  1. A vehicle scan (helps OBDMind name and cover this vehicle; scan it first with 4)")
        self.say("  2. A recipe that was tried (a code clear or service reset you ran with a plan)")
        what = {"1": "vehicle", "2": "recipe"}.get(self.ask("Choose 1 or 2: ").strip())
        if not what:
            self.say("Nothing made.")
            return
        hint = ("what happened on the vehicle, e.g. 'service light went off'" if what == "recipe"
                else "anything you know about the vehicle")
        note = self.ask(f"A short note ({hint}), or Enter to skip: ").strip()
        self.run(["share", what] + (["--note", note] if note else []))

    def _identify(self) -> Any:
        """Open the vehicle, read its VIN and pick its profile. Returns (profile, link schemes)."""
        from .api import Session

        self.say("Identifying the vehicle ...")
        with Session.open(self.link) as s:
            info = s.identify()
            schemes = set(s.link.schemes)
            prof = s.profile
        title = getattr(s.link, "title", "")
        if self.link.startswith("sim:") and title:
            self.vehicle = f"{title} (simulated)"
        else:
            self.vehicle = info.get("description") or info.get("vin") or "unknown vehicle"
        if prof:
            self.vehicle += f" (profile {prof.id})"
        return prof, schemes

    def clear(self) -> None:
        """Generic OBD-II clear only (mode 04): the engine and emissions codes, on any OBD-II
        vehicle. Clearing other modules stays a command (obdmind clear), per vehicle profile."""
        if not self._need_link():
            return
        from .api import Session

        if self.link.startswith("enet:"):
            self.say("The generic OBD-II clear needs an OBD adapter (OBDLink); the ENET cable has none. "
                     "To clear a BMW module's codes, use the command: obdmind --link enet:auto clear "
                     "--no-generic --modules <name>")
            return
        plan = Session(cli._NullLink(), None).plan_clear_dtcs(None, True, "menu")
        self._run_plan(plan.id)

    def service(self) -> None:
        if not self._need_link():
            return
        from . import features
        from .api import Session

        prof, _ = self._identify()
        if not prof or not prof.service.get("reset"):
            self.say(f"OBDMind has no service-reset recipe for this vehicle yet ({self.vehicle}).")
            have = sorted({p.name for p in profiles.all_profiles().values() if p.service.get("reset")})
            if have:
                self.say("Vehicles with one: " + ", ".join(have) + ".")
            self.say("Try it on a simulated one: menu 6, then the simulated BMW motorcycle.")
            return
        params = self.ask_params(features.service_reset_params(prof))
        if params is None:
            return
        plan = Session(cli._NullLink(), prof).plan_service_reset(params, "menu")
        self._run_plan(plan.id)

    def _run_plan(self, plan_id: str) -> None:
        """Show the plan and ask for yes: the same `plan run` as on the command line."""
        self.run(["--link", self.link, "plan", "run", plan_id])

    # -- questions --------------------------------------------------------------------------------
    def ask_params(self, wanted: Dict[str, str]) -> Optional[Dict[str, Any]]:
        out: Dict[str, Any] = {}
        for name, help_text in wanted.items():
            if name == "date":
                value = self.ask_date()
            elif name in ("mi", "km"):
                value = self.ask_number(name, 6000 if name == "mi" else 10000)
            else:
                value = self.ask(f"{help_text}: ").strip()
            if value in (None, ""):
                self.say("Nothing done.")
                return None
            out[name] = value
        return out

    def ask_date(self) -> Optional[str]:
        default = _next_year(datetime.date.today())
        for _ in range(3):
            text = self.ask(f"Next service date [{_us_date(default)}]: ").strip()
            if not text:
                return default.isoformat()
            d = parse_date(text)
            if d:
                return d.isoformat()
            self.say("Type a date like 12-04-2027 (month-day-year) or 2027-12-04.")
        return None

    def ask_number(self, unit: str, default: int) -> Optional[int]:
        word = "miles" if unit == "mi" else "km"
        for _ in range(3):
            text = self.ask(f"Distance to the next service in {word} [{default}]: ").strip().replace(",", "")
            if not text:
                return default
            if text.isdigit() and int(text) > 0:
                return int(text)
            self.say("Type a whole number, e.g. 6000.")
        return None


def _next_year(d: datetime.date) -> datetime.date:
    try:
        return d.replace(year=d.year + 1)
    except ValueError:                       # 29 February
        return d.replace(year=d.year + 1, day=28)


def _us_date(d: datetime.date) -> str:
    return d.strftime("%m-%d-%Y") if units.system() == "us" else d.isoformat()


def parse_date(text: str) -> Optional[datetime.date]:
    """2027-12-04, 12-04-2027 or 12/04/2027 (month first, as on a US dashboard)."""
    t = text.strip().replace("/", "-")
    for fmt in ("%Y-%m-%d", "%m-%d-%Y"):
        try:
            return datetime.datetime.strptime(t, fmt).date()
        except ValueError:
            pass
    return None


def main(link: Optional[str] = None) -> int:
    if not sys.stdin.isatty():
        print("The menu needs a person at the keyboard. Scripts and AI tools: use the commands "
              "(obdmind --help).")
        return 2
    return Menu(link).loop()
