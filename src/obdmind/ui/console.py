"""Progress feedback for the command line: a status line with a spinner, the current step, a progress
bar when the step has a count, and the elapsed time.

    with Status() as st:
        st.say("identifying the vehicle")      # printed as a line, and shown on the status line
        st.say("  ... 64/494")                 # counts only move the bar
        st.say("  found can:7E0 (7E 00)")

Messages go to stderr, so --json output on stdout stays clean. When stderr is not a terminal (a
pipe, a log file) there is no spinner: messages are printed as plain lines, counts left out.
"""

from __future__ import annotations

import re
import shutil
import sys
import threading
import time
from typing import IO, Optional, Tuple

SPIN = "|/-\\"
COUNT = re.compile(r"^\s*\.\.\.\s*(\d+)\s*/\s*(\d+)\s*$")
BAR = 20


class Status:
    def __init__(self, text: str = "working", stream: Optional[IO[str]] = None,
                 live: Optional[bool] = None, quiet: bool = False) -> None:
        self.stream = stream or sys.stderr
        self.quiet = quiet
        self.live = not quiet and (self.stream.isatty() if live is None else live)
        self.text = text
        self.count: Optional[Tuple[int, int]] = None
        self.t0 = time.monotonic()
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self._width = 0

    # -- API ------------------------------------------------------------------------------------
    def say(self, msg: str) -> None:
        if self.quiet:
            return
        m = COUNT.match(msg)
        with self._lock:
            if m:
                self.count = (int(m.group(1)), int(m.group(2)))
                return                              # only the bar shows counts
            self._clear()
            self._write(msg + "\n")
            if not msg.startswith(" "):             # a new step; indented lines are its details
                self.text, self.count = msg.strip(), None
            self._draw()

    __call__ = say

    def status(self, text: str) -> None:
        """Change the status line's text without printing a line (a counter that keeps moving)."""
        with self._lock:
            self.text = text

    def __enter__(self) -> "Status":
        if self.live:
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.done()

    def done(self) -> None:
        """Stop the spinner and clear its line (before printing results). Safe to call twice."""
        self._stop.set()
        if self._thread:
            self._thread.join(1.0)
        with self._lock:
            self._clear()

    # -- internals ------------------------------------------------------------------------------
    def _run(self) -> None:
        while not self._stop.wait(0.12):
            with self._lock:
                self._draw()

    def line(self) -> str:
        """The status line as it is drawn now (without the spinner character's carriage return)."""
        spin = SPIN[int((time.monotonic() - self.t0) / 0.12) % len(SPIN)]
        bar = ""
        if self.count and self.count[1]:
            done, total = self.count
            n = min(BAR, BAR * done // total)
            bar = f"[{'#' * n}{'.' * (BAR - n)}] {done}/{total}  "
        return f"{spin} {time.monotonic() - self.t0:3.0f} s  {bar}{self.text}"

    def _draw(self) -> None:
        if not self.live or self._stop.is_set():
            return
        cols = max(20, shutil.get_terminal_size((80, 24)).columns - 1)
        text = self.line()[:cols]
        self._write("\r" + text + " " * max(0, self._width - len(text)))
        self._width = len(text)

    def _clear(self) -> None:
        if self.live and self._width:
            self._write("\r" + " " * self._width + "\r")
            self._width = 0

    def _write(self, s: str) -> None:
        try:
            self.stream.write(s)
            self.stream.flush()
        except (OSError, ValueError):
            pass
