"""MCP server: lets an AI agent (Claude Desktop, Claude Code, any MCP client) drive OBDMind.

The agent gets read tools and plan-making tools. It has no tool that sends a change to the vehicle:
plans it makes are saved as files, and a person runs them with `obdmind plan run`, which
shows every byte and asks for confirmation. Every request goes through the safety gate and the
audit log (~/.obdmind/audit.jsonl).

Claude Code:     claude mcp add obdmind -- obdmind mcp
Claude Desktop:  {"mcpServers": {"obdmind": {"command": "obdmind", "args": ["mcp"]}}}
Needs the optional dependency: pip install "obdmind[mcp]"
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from . import profiles
from .api import Session
from .errors import ObdMindError


class Tools:
    """The tool functions, kept free of MCP so they can be tested and reused."""

    def __init__(self, link: Optional[str] = None, profile: Optional[str] = None) -> None:
        self.session: Optional[Session] = None
        self.default_link, self.default_profile = link, profile

    def _s(self) -> Session:
        if not self.session:
            if not self.default_link:
                raise ObdMindError("not connected: call connect first (e.g. link='mx:auto')")
            self.connect(self.default_link, self.default_profile)
        assert self.session
        return self.session

    def connect(self, link: str, profile: Optional[str] = None) -> Dict[str, Any]:
        """Open a link to the vehicle. link: 'mx:auto' (OBDLink MX), 'enet:auto' (BMW ENET cable),
        'sim:demo' (simulated car). profile: optional profile id from list_profiles."""
        if self.session:
            self.session.close()
        self.session = Session.open(link, profile)
        return {"connected": link, "profile": profile}

    def list_profiles(self) -> List[Dict[str, Any]]:
        """Vehicle profiles OBDMind knows: modules, service data, whether a reset recipe exists."""
        return [p.summary() for p in profiles.all_profiles().values()]

    def use_profile(self, profile: str) -> Dict[str, Any]:
        """Select the vehicle profile for this session."""
        return self._s().use_profile(profile)

    def identify(self) -> Dict[str, Any]:
        """Read the VIN and find matching profiles (selects the profile if exactly one matches)."""
        return self._s().identify()

    def explain_codes(self, codes: List[str], make: str = "", module: str = "") -> List[Dict[str, Any]]:
        """Explain trouble codes without a vehicle: description (from OBDMind's tables, which may
        not know manufacturer codes), what the code's form says (system, generic or manufacturer,
        failure type). Give make (bmw, gm, ...) and module for manufacturer codes."""
        from . import codes as codesmod
        from .protocols.dtc import Dtc

        out = []
        for c in codes:
            d = Dtc(c.upper(), c.upper().replace("-", ""), "", module=module)
            codesmod.annotate([d], make.lower())
            out.append(d.to_dict())
        return out

    def decode_vin(self, vin: str) -> Dict[str, Any]:
        """Decode a VIN without a vehicle: model year, make, and (online, NHTSA vPIC) model, trim,
        engine, body; plus the profiles that match it."""
        from . import vin as vinmod

        d = vinmod.decode(vin)
        d["description"] = vinmod.describe(d)
        d["matching_profiles"] = [p.id for p in profiles.for_vin(d["vin"], d)]
        return d

    def scan_vehicle(self, make: Optional[str] = None, deep: bool = False) -> Dict[str, Any]:
        """For a vehicle no profile describes (or to check one): find every module by address, read
        its identification and trouble codes, write a capture and a draft profile to ~/.obdmind
        (read-only; takes 1-3 minutes). Returns a summary, the modules and the file paths."""
        r = self._s().scan_vehicle(make, deep)
        cap = r["capture"]
        return {"summary": r["summary"], "files": r["files"], "vehicle": cap["vehicle"],
                "generic": cap["generic"], "modules": cap["modules"]}

    def discover_modules(self) -> List[str]:
        """Find modules by sending TesterPresent across the profile's address range (read-only)."""
        return self._s().discover_modules()

    def module_ident(self, module: str) -> Dict[str, Any]:
        """Identification data of one module (part numbers, software version, VIN)."""
        return self._s().module_ident(module)

    def scan_dtcs(self, modules: Optional[List[str]] = None, generic: bool = True) -> Dict[str, Any]:
        """Read trouble codes from generic OBD-II and every module in the profile."""
        return self._s().scan_dtcs(modules, generic)

    def read_freeze_frame(self) -> Dict[str, Any]:
        """Generic OBD-II freeze frame (mode 02): the readings an engine or emissions ECU saved when
        it stored a code (engine speed, load, coolant temperature, fuel trims, speed...), with the
        code that caused it. "shown" is the value in the user's units; value / unit are metric.
        scan_dtcs and scan_vehicle include the same data (without "shown")."""
        return self._s().read_freeze_frame()

    def read_did(self, module: str, did: str) -> Dict[str, Any]:
        """Read one UDS data identifier (hex, e.g. 'F190') from a module name or address ('bmw:12')."""
        return self._s().read_did(module, int(did, 16))

    def send_read_request(self, module: str, request_hex: str) -> Dict[str, Any]:
        """Send any read-only diagnostic request (e.g. '19 02 FF', '22 F1 90', '01 0C'). Requests that
        would change the vehicle are refused: use the plan tools instead."""
        return self._s().send_read_request(module, request_hex)

    def service_status(self) -> Dict[str, Any]:
        """Service reminder data the profile knows (next service date, distance left, odometer)."""
        return self._s().service_status()

    def service_reset_parameters(self) -> Dict[str, str]:
        """Parameters the profile's service-reset recipe needs, with descriptions."""
        from .features import service_reset_params

        prof = self._s().profile
        if not prof:
            raise ObdMindError("no profile selected")
        return service_reset_params(prof)

    def plan_service_reset(self, params: Dict[str, Any]) -> Dict[str, Any]:
        """Prepare (not send) a service-reminder reset. Returns the plan; a person must run it with
        `obdmind plan run` after reviewing it."""
        plan = self._s().plan_service_reset(params, created_by="ai-agent (mcp)")
        return {"plan_id": plan.id, "verified_recipe": plan.verified, "plan": plan.describe(),
                "next": f"Ask the user to review and run: obdmind --link <link> plan run {plan.id}"}

    def plan_clear_dtcs(self, modules: Optional[List[str]] = None, generic: bool = True) -> Dict[str, Any]:
        """Prepare (not send) clearing trouble codes. A person must run the plan."""
        plan = self._s().plan_clear_dtcs(modules, generic, created_by="ai-agent (mcp)")
        return {"plan_id": plan.id, "plan": plan.describe(),
                "next": f"Ask the user to review and run: obdmind --link <link> plan run {plan.id}"}


INSTRUCTIONS = (
    "OBDMind talks to a vehicle through an adapter. Start with connect (or list_profiles), then identify. "
    "If no profile matches the vehicle, scan_vehicle finds its modules and codes without one. "
    "Every tool only reads, except the plan_* tools, which save a plan file and send nothing: the user "
    "must review and run it with `obdmind plan run`. Never tell the user a change was made "
    "until they report running the plan."
)


def build_server(tools: Tools) -> Any:
    try:  # mcp 2.x
        from mcp.server.mcpserver import MCPServer as Server
    except ImportError:  # mcp 1.x
        from mcp.server.fastmcp import FastMCP as Server

    server = Server("OBDMind", instructions=INSTRUCTIONS)
    for name in ("connect", "list_profiles", "use_profile", "identify", "decode_vin", "explain_codes", "scan_vehicle", "discover_modules", "module_ident",
                 "scan_dtcs", "read_freeze_frame", "read_did", "send_read_request", "service_status", "service_reset_parameters",
                 "plan_service_reset", "plan_clear_dtcs"):
        server.tool()(getattr(tools, name))
    return server


def main(link: Optional[str] = None, profile: Optional[str] = None) -> int:
    try:
        server = build_server(Tools(link, profile))
    except ImportError:
        print('The MCP server needs the mcp package: pip install "obdmind[mcp]"')
        return 1
    server.run()
    return 0
