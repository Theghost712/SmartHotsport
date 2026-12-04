from dataclasses import dataclass, field
from enum import StrEnum
from typing import Protocol


class Capability(StrEnum):
    HEALTH = "health"
    LIST_SESSIONS = "list_sessions"
    LOGIN_CLIENT = "login_client"
    DISCONNECT = "disconnect"


class DriverError(Exception):
    """The router could not be reached or refused the command."""


@dataclass
class HealthResult:
    ok: bool
    latency_ms: int | None = None
    version: str = ""
    active_sessions: int | None = None
    error: str = ""


@dataclass
class ActiveSession:
    user: str
    mac_address: str
    address: str
    uptime: str = ""
    extra: dict = field(default_factory=dict)


class DeviceDriver(Protocol):
    """What SmartHotspot can ask a router to do. The dashboard hides what is missing."""

    capabilities: frozenset[Capability]

    def check_health(self, device) -> HealthResult: ...

    def list_active_sessions(self, device) -> list[ActiveSession]: ...

    def login_client(self, device, *, code: str, mac_address: str, ip_address: str) -> None: ...

    def disconnect(self, device, *, username: str) -> int: ...
