"""MikroTik RouterOS API driver (SDD 6.6, FR-136, FR-141).

Talks to the router over the WireGuard tunnel only (NFR-038), on the router's
server-1 tunnel address, with the per-device API password from the set-up script.
"""

import time

import librouteros
from django.conf import settings
from librouteros.exceptions import LibRouterosError

from apps.core import crypto

from .base import ActiveSession, Capability, DriverError, HealthResult

TIMEOUT_SECONDS = 5


class MikroTikDriver:
    capabilities = frozenset(Capability)

    def _connect(self, device):
        if not device.api_password_enc:
            raise DriverError("Device has no API password; run the set-up script first")
        password = crypto.decrypt(device.api_password_enc, context=f"device-api:{device.id}")
        try:
            return librouteros.connect(
                host=str(device.tunnel_ip),
                username=settings.ROUTEROS_API_USER,
                password=password,
                port=settings.ROUTEROS_API_PORT,
                timeout=TIMEOUT_SECONDS,
            )
        except (OSError, LibRouterosError) as exc:
            raise DriverError(f"API connection failed: {exc.__class__.__name__}") from exc

    def check_health(self, device) -> HealthResult:
        started = time.monotonic()
        try:
            api = self._connect(device)
        except DriverError as exc:
            return HealthResult(ok=False, error=str(exc))
        try:
            resource = next(iter(api.path("system", "resource")), {})
            active = sum(1 for _ in api.path("ip", "hotspot", "active"))
        except (OSError, LibRouterosError) as exc:
            return HealthResult(ok=False, error=f"API command failed: {exc.__class__.__name__}")
        finally:
            api.close()
        return HealthResult(
            ok=True,
            latency_ms=int((time.monotonic() - started) * 1000),
            version=str(resource.get("version", ""))[:40],
            active_sessions=active,
        )

    def list_active_sessions(self, device) -> list[ActiveSession]:
        api = self._connect(device)
        try:
            return [
                ActiveSession(
                    user=row.get("user", ""),
                    mac_address=row.get("mac-address", ""),
                    address=row.get("address", ""),
                    uptime=row.get("uptime", ""),
                )
                for row in api.path("ip", "hotspot", "active")
            ]
        except (OSError, LibRouterosError) as exc:
            raise DriverError(f"API command failed: {exc.__class__.__name__}") from exc
        finally:
            api.close()

    def login_client(self, device, *, code: str, mac_address: str, ip_address: str) -> None:
        api = self._connect(device)
        try:
            active = api.path("ip", "hotspot", "active")
            tuple(
                active(
                    "login",
                    user=code,
                    password=code,
                    **{"mac-address": mac_address, "ip": ip_address},
                )
            )
        except (OSError, LibRouterosError) as exc:
            raise DriverError(f"Login command failed: {exc.__class__.__name__}") from exc
        finally:
            api.close()

    def disconnect(self, device, *, username: str) -> int:
        api = self._connect(device)
        try:
            active = api.path("ip", "hotspot", "active")
            ids = [row[".id"] for row in active if row.get("user") == username]
            if ids:
                active.remove(*ids)
            return len(ids)
        except (OSError, LibRouterosError) as exc:
            raise DriverError(f"Disconnect failed: {exc.__class__.__name__}") from exc
        finally:
            api.close()
