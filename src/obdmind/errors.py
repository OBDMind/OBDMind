"""Exceptions shared by every layer."""


class ObdMindError(RuntimeError):
    """Base class for OBDMind errors."""


class LinkError(ObdMindError):
    """The adapter or network link failed (port closed, adapter error, connection lost)."""


class NoResponse(LinkError):
    """The request went out but no module answered in time."""


class BusError(LinkError):
    """The adapter saw errors on the vehicle bus (wrong speed, wiring fault). Stop sending: more
    frames could disturb the vehicle's own traffic."""


class NegativeResponse(ObdMindError):
    """A module answered with a negative response (7F <sid> <nrc>)."""

    def __init__(self, sid: int, nrc: int, name: str = "") -> None:
        self.sid, self.nrc, self.name = sid, nrc, name
        super().__init__(f"negative response to 0x{sid:02X}: NRC 0x{nrc:02X} {name}".strip())


class NotAllowed(ObdMindError):
    """A request that changes the vehicle was attempted outside an approved plan."""


class ProfileError(ObdMindError):
    """A vehicle profile is missing, invalid, or lacks what was asked of it."""
