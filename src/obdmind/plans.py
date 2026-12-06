"""Plans: the only way a request that changes the vehicle is sent.

A plan is a list of exact requests with a description, written to a JSON file. Anyone (a feature,
the CLI, an AI agent through MCP) can create one. Running it needs a person: run_plan() refuses a
plan that was not approved, and the CLI approves only after showing every byte and getting a typed
confirmation. Plans built from unverified profile recipes are refused unless explicitly allowed.
"""

from __future__ import annotations

import dataclasses
import datetime
import json
import os
import pathlib
import uuid
from typing import Any, Dict, List, Optional

from .errors import NotAllowed, ObdMindError
from .links.base import Address
from .protocols.uds import NRC
from .safety import GuardedLink, is_read_only


@dataclasses.dataclass
class Step:
    addr: str            # address key, e.g. "bmw:12"
    request: str         # hex, e.g. "2E E1 2D 27 10"
    description: str
    expect: str = ""     # hex prefix of the expected positive answer ("" = any positive answer)

    def request_bytes(self) -> bytes:
        return bytes.fromhex(self.request.replace(" ", ""))


@dataclasses.dataclass
class Plan:
    title: str
    vehicle: str
    steps: List[Step]
    verified: bool = False           # recipe confirmed on a real vehicle of this type
    notes: str = ""
    id: str = dataclasses.field(default_factory=lambda: uuid.uuid4().hex[:8])
    created: str = dataclasses.field(default_factory=lambda: datetime.datetime.now().isoformat(timespec="seconds"))
    created_by: str = "obdmind"
    approved_by: Optional[str] = None
    approved_at: Optional[str] = None
    profile: str = ""                # the profile the recipe came from (for sharing a recipe)
    results: Optional[List[Dict[str, Any]]] = None   # each step's answer, once run
    ran_at: Optional[str] = None

    def changes(self) -> List[Step]:
        return [s for s in self.steps if not is_read_only(s.request_bytes())]

    def describe(self) -> str:
        lines = [f"Plan {self.id}: {self.title}", f"  vehicle: {self.vehicle}",
                 f"  created by {self.created_by} at {self.created}",
                 f"  recipe tested on this model: {'yes' if self.verified else 'NO (see notes)'}"]
        if self.notes:
            lines.append(f"  notes: {self.notes}")
        for i, s in enumerate(self.steps, 1):
            kind = "read  " if is_read_only(s.request_bytes()) else "CHANGE"
            lines.append(f"  {i}. [{kind}] {s.addr:8s} {s.request:30s} {s.description}")
        return "\n".join(lines)

    def to_dict(self) -> Dict[str, Any]:
        return dataclasses.asdict(self)

    @classmethod
    def from_dict(cls, d: Dict[str, Any]) -> "Plan":
        d = dict(d)
        d["steps"] = [Step(**s) for s in d.get("steps", [])]
        return cls(**d)

    def save(self, folder: Optional[pathlib.Path] = None) -> pathlib.Path:
        folder = folder or plans_dir()
        folder.mkdir(parents=True, exist_ok=True)
        path = folder / f"plan-{self.id}.json"
        path.write_text(json.dumps(self.to_dict(), indent=2), encoding="utf-8")
        return path

    @classmethod
    def load(cls, path_or_id: str) -> "Plan":
        p = pathlib.Path(path_or_id)
        if not p.exists():
            p = plans_dir() / f"plan-{path_or_id}.json"
        return cls.from_dict(json.loads(p.read_text(encoding="utf-8")))


def newest_unrun() -> Optional["Plan"]:
    """The most recently made plan that has not been approved / run yet."""
    folder = plans_dir()
    files = sorted(folder.glob("plan-*.json"), key=lambda p: p.stat().st_mtime, reverse=True) if folder.is_dir() else []
    for p in files:
        plan = Plan.load(str(p))
        if not plan.approved_by:
            return plan
    return None


def plans_dir() -> pathlib.Path:
    return pathlib.Path(os.environ.get("OBDMIND_HOME", pathlib.Path.home() / ".obdmind")) / "plans"


def approve(plan: Plan, who: str) -> None:
    plan.approved_by = who
    plan.approved_at = datetime.datetime.now().isoformat(timespec="seconds")


def run_plan(plan: Plan, link: GuardedLink, allow_unverified: bool = False) -> List[Dict[str, Any]]:
    """Send every step in order; stop at the first failure."""
    if not plan.approved_by:
        raise NotAllowed(f"plan {plan.id} was not approved by a person")
    if not plan.verified and not allow_unverified:
        raise NotAllowed(f"plan {plan.id} comes from an unverified recipe; "
                         "run it only if you accept the risk (allow_unverified)")
    allowed = {(Address.parse(s.addr).key(), s.request_bytes()) for s in plan.steps}
    link.audit.write("plan-start", plan=plan.id, title=plan.title, approved_by=plan.approved_by)
    results: List[Dict[str, Any]] = []
    with link.authorize(plan.id, allowed):
        for i, s in enumerate(plan.steps, 1):
            req = s.request_bytes()
            try:
                ans = link.request(Address.parse(s.addr), req, timeout=5.0)
            except ObdMindError as exc:
                results.append({"step": i, "ok": False, "error": str(exc)})
                break
            ok = len(ans) > 0 and ans[0] == (req[0] + 0x40) & 0xFF
            if ok and s.expect:
                ok = ans.hex().upper().startswith(s.expect.replace(" ", "").upper())
            res: Dict[str, Any] = {"step": i, "ok": ok, "answer": ans.hex(" ").upper()}
            if len(ans) >= 3 and ans[0] == 0x7F:
                res["nrc"] = f"0x{ans[2]:02X} {NRC.get(ans[2], '')}".strip()
            results.append(res)
            if not ok:
                break
    link.audit.write("plan-end", plan=plan.id, results=results)
    plan.results = results
    plan.ran_at = datetime.datetime.now().isoformat(timespec="seconds")
    return results
