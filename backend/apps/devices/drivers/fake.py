"""In-memory driver for tests and local demos (DEVICE_DRIVER_MODE=fake)."""

from .base import ActiveSession, Capability, DriverError, HealthResult


class FakeDriver:
    capabilities = frozenset(Capability)
    #: Device IDs whose health checks fail, set by tests.
    unreachable: set = set()
    logins: list = []
    disconnects: list = []

    def check_health(self, device) -> HealthResult:
        if str(device.id) in self.unreachable:
            return HealthResult(ok=False, error="timeout")
        return HealthResult(ok=True, latency_ms=12, version="7.16.2 (stable)", active_sessions=0)

    def list_active_sessions(self, device) -> list[ActiveSession]:
        return []

    def login_client(self, device, *, code: str, mac_address: str, ip_address: str) -> None:
        if str(device.id) in self.unreachable:
            raise DriverError("timeout")
        FakeDriver.logins.append((str(device.id), code, mac_address, ip_address))

    def disconnect(self, device, *, username: str) -> int:
        FakeDriver.disconnects.append((str(device.id), username))
        return 1
