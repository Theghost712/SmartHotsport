"""TP-Link Omada controller driver (External Portal Server API; docs/adr/0003).

Omada access points and gateways are managed by an Omada Controller (software,
OC200/OC300 hardware, or cloud-based). SmartHotspot talks to the controller, not to
the access points, with a Hotspot Operator account, as TP-Link documents for
"External Portal Server" (FAQ 3231 for Controller 5.0.15 to 6.2.0, document 132060
for 6.2.10 and later):

* ``POST {controller}/{controller id}/api/v2/hotspot/login`` with ``name`` and
  ``password`` returns ``result.token`` (sent back as ``Csrf-Token``) and a session
  cookie (``TPOMADA_SESSIONID``; ``TPEAP_SESSIONID`` before 5.11).
* ``POST {controller}/{controller id}/api/v2/hotspot/extPortal/auth`` lets a client
  online until ``time``. ``time`` and the redirect's ``t`` are microseconds up to
  6.2.0 and milliseconds from 6.2.10, which is why the controller version is saved.

The device's settings are kept encrypted in ``api_password_enc`` (JSON), like the
MikroTik API password.
"""

from __future__ import annotations

import json
import re
import ssl
import time
import urllib.error
import urllib.request
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from http.cookies import SimpleCookie

from apps.core import crypto

from .base import ActiveSession, Capability, DriverError, HealthResult

TIMEOUT_SECONDS = 10
MAX_RESPONSE_BYTES = 1_000_000
SESSION_COOKIES = ("TPOMADA_SESSIONID", "TPEAP_SESSIONID")
MILLISECONDS_FROM = (6, 2, 10)
MAC_PATTERN = re.compile(r"^[0-9A-F]{2}([-:][0-9A-F]{2}){5}$")
CONTROLLER_ID_PATTERN = re.compile(r"^[0-9A-Za-z]{6,64}$")
REQUIRED = ("controller_url", "controller_id", "site", "username", "password", "version")


def parse_version(text: str) -> tuple[int, ...]:
    """``"6.2.10.13"`` -> ``(6, 2, 10, 13)``; raises ValueError for anything else."""
    parts = str(text or "").strip().split(".")
    if len(parts) < 2 or not all(part.isdigit() for part in parts):
        raise ValueError(f"not a controller version: {text!r}")
    return tuple(int(part) for part in parts)


def omada_mac(mac: str) -> str:
    """Omada writes MAC addresses as ``AA-BB-CC-DD-EE-FF``."""
    text = str(mac or "").strip().upper().replace(":", "-")
    if not MAC_PATTERN.match(text):
        raise DriverError(f"not a MAC address: {mac!r}")
    return text


def validate_config(raw: Mapping) -> dict:
    """The saved settings, checked and normalised. Raises ValueError with a reason."""
    config = {key: str(raw.get(key) or "").strip() for key in REQUIRED}
    missing = [key for key, value in config.items() if not value]
    if missing:
        raise ValueError(f"missing: {', '.join(missing)}")
    config["controller_url"] = config["controller_url"].rstrip("/")
    if not config["controller_url"].startswith(("https://", "http://")):
        raise ValueError("controller_url must start with https://")
    if not CONTROLLER_ID_PATTERN.match(config["controller_id"]):
        raise ValueError("controller_id is the ID in the controller's address, letters and digits")
    parse_version(config["version"])
    config["verify_tls"] = raw.get("verify_tls", True) is not False
    return config


@dataclass
class Session:
    token: str
    cookie: str


class OmadaClient:
    """One controller. ``transport`` replaces the HTTP call in tests."""

    def __init__(self, config: Mapping, transport=None):
        self.config = validate_config(config)
        self.transport = transport or self._send
        self.version = parse_version(self.config["version"])

    # --- HTTP ---------------------------------------------------------------------------
    def _send(self, method: str, url: str, *, headers: dict, body: dict | None = None):
        data = None if body is None else json.dumps(body).encode()
        request_headers = {"Accept": "application/json", **headers}
        if data is not None:
            request_headers["Content-Type"] = "application/json"
        if not url.startswith(("https://", "http://")):
            raise DriverError("Omada controller URLs must start with https://")
        context = ssl.create_default_context()
        if not self.config["verify_tls"]:
            # Many controllers use a self-signed certificate; the owner chose to allow it.
            context.check_hostname = False
            context.verify_mode = ssl.CERT_NONE
        request = urllib.request.Request(  # noqa: S310 - scheme checked above
            url, data=data, method=method, headers=request_headers
        )
        try:
            with urllib.request.urlopen(  # noqa: S310 - scheme checked above
                request, timeout=TIMEOUT_SECONDS, context=context
            ) as reply:
                status, raw, cookies = (
                    reply.status,
                    reply.read(MAX_RESPONSE_BYTES),
                    reply.headers.get_all("Set-Cookie") or [],
                )
        except urllib.error.HTTPError as exc:
            status, raw, cookies = exc.code, (exc.read(MAX_RESPONSE_BYTES) if exc.fp else b""), []
        except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
            raise DriverError(f"Controller unreachable: {exc.__class__.__name__}") from exc
        try:
            payload = json.loads(raw) if raw else None
        except ValueError:
            payload = None
        return status, payload, cookies

    def _url(self, path: str) -> str:
        return f"{self.config['controller_url']}/{self.config['controller_id']}{path}"

    @staticmethod
    def _check(status: int, payload, action: str) -> dict:
        if status >= 300 or not isinstance(payload, Mapping):
            raise DriverError(f"{action} failed: HTTP {status}")
        if payload.get("errorCode") != 0:
            message = str(payload.get("msg") or "")[:120]
            raise DriverError(f"{action} refused: errorCode {payload.get('errorCode')} {message}")
        return payload

    # --- the API ------------------------------------------------------------------------
    def login(self) -> Session:
        status, payload, cookies = self.transport(
            "POST",
            self._url("/api/v2/hotspot/login"),
            headers={},
            body={"name": self.config["username"], "password": self.config["password"]},
        )
        payload = self._check(status, payload, "Hotspot operator login")
        result = payload.get("result")
        token = result.get("token") if isinstance(result, Mapping) else None
        if not token:
            raise DriverError("Hotspot operator login returned no token")
        jar = SimpleCookie()
        for header in cookies:
            jar.load(header)
        for name in SESSION_COOKIES:
            if name in jar:
                return Session(token=str(token), cookie=f"{name}={jar[name].value}")
        raise DriverError("Hotspot operator login returned no session cookie")

    def time_value(self, when: datetime) -> int:
        """``when`` in the controller's unit: microseconds before 6.2.10, else milliseconds."""
        seconds = when.timestamp()
        if self.version >= MILLISECONDS_FROM:
            return int(seconds * 1000)
        return int(seconds * 1_000_000)

    def authorize(
        self,
        *,
        client_mac: str,
        until: datetime,
        ap_mac: str = "",
        ssid_name: str = "",
        radio_id: str = "",
        gateway_mac: str = "",
        vid: str = "",
        client_ip: str = "",
        traffic_limit_bytes: int | None = None,
        download_kbps: int | None = None,
        upload_kbps: int | None = None,
        session: Session | None = None,
    ) -> None:
        """Let a client online until ``until`` through an access point or a gateway."""
        if until.tzinfo is None:
            raise DriverError("authorize needs a timezone-aware time")
        if until <= datetime.now(UTC):
            raise DriverError("authorize needs a time in the future")
        body: dict = {"clientMac": omada_mac(client_mac), "authType": "4"}
        if ap_mac:
            body.update(apMac=omada_mac(ap_mac), ssidName=ssid_name, radioId=str(radio_id))
            if not ssid_name or str(radio_id) not in ("0", "1", "2"):
                raise DriverError("an access point client needs ssidName and radioId")
        elif gateway_mac:
            body.update(gatewayMac=omada_mac(gateway_mac), vid=str(vid))
        else:
            raise DriverError("authorize needs apMac (wireless) or gatewayMac (wired)")
        body["time"] = self.time_value(until)
        if self.version >= MILLISECONDS_FROM:
            body["clientIp"] = client_ip
            if ap_mac:
                body["originUrl"] = ""
            for key, value in (
                ("totalTrafficLimitBytes", traffic_limit_bytes),
                ("downloadRateLimitKbps", download_kbps),
                ("uploadRateLimitKbps", upload_kbps),
            ):
                if value is not None:
                    body[key] = int(value)
        else:
            body["site"] = self.config["site"]
        session = session or self.login()
        status, payload, _ = self.transport(
            "POST",
            self._url("/api/v2/hotspot/extPortal/auth"),
            headers={"Csrf-Token": session.token, "Cookie": session.cookie},
            body=body,
        )
        self._check(status, payload, "Client authorization")


def device_config(device) -> dict:
    if not device.api_password_enc:
        raise DriverError("Omada controller not configured; save its details first")
    try:
        raw = json.loads(crypto.decrypt(device.api_password_enc, context=f"device-api:{device.id}"))
    except (crypto.DecryptionError, ValueError, TypeError) as exc:
        raise DriverError("Saved Omada settings could not be read; save them again") from exc
    if not isinstance(raw, Mapping):
        raise DriverError("Saved Omada settings could not be read; save them again")
    return dict(raw)


class OmadaDriver:
    """Health through the controller. Client sessions run in the controller, not here."""

    capabilities = frozenset({Capability.HEALTH})
    client_class = OmadaClient

    def client(self, device) -> OmadaClient:
        try:
            return self.client_class(device_config(device))
        except ValueError as exc:
            raise DriverError(f"Omada settings incomplete: {exc}") from exc

    def check_health(self, device) -> HealthResult:
        started = time.monotonic()
        try:
            client = self.client(device)
            client.login()
        except DriverError as exc:
            return HealthResult(ok=False, error=str(exc)[:255])
        return HealthResult(
            ok=True,
            latency_ms=int((time.monotonic() - started) * 1000),
            version=f"Omada {client.config['version']}"[:40],
        )

    def list_active_sessions(self, device) -> list[ActiveSession]:
        raise DriverError("Omada sessions are listed in the Omada Controller")

    def login_client(self, device, *, code: str, mac_address: str, ip_address: str) -> None:
        raise DriverError("Omada clients are let online through the external portal flow")

    def disconnect(self, device, *, username: str) -> int:
        raise DriverError("Omada clients are disconnected in the Omada Controller")
