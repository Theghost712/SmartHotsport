"""TP-Link Omada: controller client, driver, registration and settings API (ADR 0003).

The controller is replaced by ``Controller``, which records what it is sent.
"""

import json
import ssl
import urllib.error
from datetime import UTC, datetime, timedelta
from io import BytesIO
from types import SimpleNamespace

import pytest

from apps.audit.models import AuditLog
from apps.core import crypto
from apps.devices import services
from apps.devices.drivers import Capability, DriverError, get_driver
from apps.devices.drivers.mikrotik import MikroTikDriver
from apps.devices.drivers.omada import (
    OmadaClient,
    OmadaDriver,
    Session,
    omada_mac,
    parse_version,
    validate_config,
)
from apps.devices.models import NetworkDevice
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db

V5 = {
    "controller_url": "https://omada.test:8043/",
    "controller_id": "abcdef0123456789abcdef0123456789",
    "site": "Default",
    "username": "operator",
    "password": "op-secret",
    "version": "5.15.20",
}
V6 = {**V5, "version": "6.2.10"}
LATER = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)


class Controller:
    """An Omada controller's hotspot API."""

    def __init__(self):
        self.calls = []
        self.login_reply = (
            200,
            {"errorCode": 0, "msg": "Hotspot log in successfully.", "result": {"token": "csrf-1"}},
            ["TPOMADA_SESSIONID=sess-1; Path=/; HttpOnly"],
        )
        self.auth_reply = (200, {"errorCode": 0}, [])

    def __call__(self, method, url, *, headers, body=None):
        self.calls.append(SimpleNamespace(method=method, url=url, headers=headers, body=body))
        if url.endswith("/api/v2/hotspot/login"):
            return self.login_reply
        if url.endswith("/api/v2/hotspot/extPortal/auth"):
            return self.auth_reply
        raise AssertionError(url)


@pytest.fixture
def controller():
    return Controller()


def client(config=V5, controller=None):
    return OmadaClient(config, transport=controller)


# --- small pieces ---------------------------------------------------------------------


class TestHelpers:
    def test_versions(self):
        assert parse_version("6.2.10.13") == (6, 2, 10, 13)
        assert parse_version(" 5.15 ") == (5, 15)
        for bad in ("", "6", "6.x", "v6.2"):
            with pytest.raises(ValueError):
                parse_version(bad)

    def test_mac_addresses_in_omada_form(self):
        assert omada_mac("aa:bb:cc:00:11:22") == "AA-BB-CC-00-11-22"
        assert omada_mac("AA-BB-CC-00-11-22") == "AA-BB-CC-00-11-22"
        with pytest.raises(DriverError):
            omada_mac("not-a-mac")

    def test_config_is_normalised(self):
        config = validate_config(V5)
        assert config["controller_url"] == "https://omada.test:8043"
        assert config["verify_tls"] is True
        assert validate_config({**V5, "verify_tls": False})["verify_tls"] is False

    @pytest.mark.parametrize(
        ("change", "reason"),
        [
            ({"username": ""}, "missing: username"),
            ({"controller_url": "omada.test"}, "https://"),
            ({"controller_id": "bad id!"}, "controller_id"),
            ({"version": "latest"}, "controller version"),
        ],
    )
    def test_config_problems(self, change, reason):
        with pytest.raises(ValueError, match=reason):
            validate_config({**V5, **change})


# --- operator login ---------------------------------------------------------------------


class TestLogin:
    def test_token_and_session_cookie(self, controller):
        session = client(V5, controller).login()
        assert session == Session(token="csrf-1", cookie="TPOMADA_SESSIONID=sess-1")
        (call,) = controller.calls
        assert call.method == "POST"
        assert call.url == (
            "https://omada.test:8043/abcdef0123456789abcdef0123456789/api/v2/hotspot/login"
        )
        assert call.body == {"name": "operator", "password": "op-secret"}

    def test_older_cookie_name(self, controller):
        controller.login_reply = (
            200,
            {"errorCode": 0, "result": {"token": "t"}},
            ["TPEAP_SESSIONID=old-1; Path=/"],
        )
        assert client(V5, controller).login().cookie == "TPEAP_SESSIONID=old-1"

    @pytest.mark.parametrize(
        ("reply", "message"),
        [
            ((200, {"errorCode": -30109, "msg": "Invalid username"}, []), "-30109"),
            ((500, None, []), "HTTP 500"),
            ((200, {"errorCode": 0, "result": {}}, ["TPOMADA_SESSIONID=s"]), "no token"),
            ((200, {"errorCode": 0, "result": {"token": "t"}}, []), "no session cookie"),
        ],
    )
    def test_refusals(self, controller, reply, message):
        controller.login_reply = reply
        with pytest.raises(DriverError, match=message):
            client(V5, controller).login()


# --- client authorization ------------------------------------------------------------------


class TestAuthorize:
    def test_v5_access_point_client(self, controller):
        client(V5, controller).authorize(
            client_mac="aa:bb:cc:00:11:22",
            ap_mac="10:27:f5:00:00:01",
            ssid_name="Mama WiFi",
            radio_id="1",
            until=LATER,
        )
        login_call, auth = controller.calls
        assert auth.url.endswith("/abcdef0123456789abcdef0123456789/api/v2/hotspot/extPortal/auth")
        assert auth.headers == {"Csrf-Token": "csrf-1", "Cookie": "TPOMADA_SESSIONID=sess-1"}
        assert auth.body == {
            "clientMac": "AA-BB-CC-00-11-22",
            "authType": "4",
            "apMac": "10-27-F5-00-00-01",
            "ssidName": "Mama WiFi",
            "radioId": "1",
            "time": int(LATER.timestamp()) * 1_000_000,
            "site": "Default",
        }

    def test_v5_gateway_client(self, controller):
        client(V5, controller).authorize(
            client_mac="AA-BB-CC-00-11-22", gateway_mac="10-27-F5-00-00-02", vid="10", until=LATER
        )
        assert controller.calls[1].body == {
            "clientMac": "AA-BB-CC-00-11-22",
            "authType": "4",
            "gatewayMac": "10-27-F5-00-00-02",
            "vid": "10",
            "time": int(LATER.timestamp()) * 1_000_000,
            "site": "Default",
        }

    def test_v6_2_10_uses_milliseconds_and_new_fields(self, controller):
        client(V6, controller).authorize(
            client_mac="AA-BB-CC-00-11-22",
            ap_mac="10-27-F5-00-00-01",
            ssid_name="Mama WiFi",
            radio_id="0",
            client_ip="192.168.0.20",
            until=LATER,
            traffic_limit_bytes=1_000_000_000,
            download_kbps=2048,
            upload_kbps=512,
        )
        assert controller.calls[1].body == {
            "clientMac": "AA-BB-CC-00-11-22",
            "authType": "4",
            "apMac": "10-27-F5-00-00-01",
            "ssidName": "Mama WiFi",
            "radioId": "0",
            "time": int(LATER.timestamp()) * 1000,
            "clientIp": "192.168.0.20",
            "originUrl": "",
            "totalTrafficLimitBytes": 1_000_000_000,
            "downloadRateLimitKbps": 2048,
            "uploadRateLimitKbps": 512,
        }

    def test_v6_2_10_gateway_has_no_origin_url_or_unset_limits(self, controller):
        client(V6, controller).authorize(
            client_mac="AA-BB-CC-00-11-22", gateway_mac="10-27-F5-00-00-02", vid="1", until=LATER
        )
        body = controller.calls[1].body
        assert "originUrl" not in body and "totalTrafficLimitBytes" not in body
        assert body["clientIp"] == "" and "site" not in body

    def test_existing_session_is_reused(self, controller):
        session = Session(token="kept", cookie="TPOMADA_SESSIONID=kept")
        client(V5, controller).authorize(
            client_mac="AA-BB-CC-00-11-22",
            gateway_mac="10-27-F5-00-00-02",
            until=LATER,
            session=session,
        )
        (call,) = controller.calls
        assert call.headers["Csrf-Token"] == "kept"

    @pytest.mark.parametrize(
        ("kwargs", "message"),
        [
            ({}, "apMac"),
            ({"ap_mac": "10-27-F5-00-00-01", "ssid_name": "", "radio_id": "1"}, "ssidName"),
            ({"ap_mac": "10-27-F5-00-00-01", "ssid_name": "S", "radio_id": "7"}, "radioId"),
            ({"gateway_mac": "nope"}, "MAC"),
        ],
    )
    def test_bad_requests_are_not_sent(self, controller, kwargs, message):
        with pytest.raises(DriverError, match=message):
            client(V5, controller).authorize(client_mac="AA-BB-CC-00-11-22", until=LATER, **kwargs)
        assert controller.calls == []

    def test_time_must_be_future_and_aware(self, controller):
        omada = client(V5, controller)
        with pytest.raises(DriverError, match="future"):
            omada.authorize(
                client_mac="AA-BB-CC-00-11-22",
                gateway_mac="10-27-F5-00-00-02",
                until=datetime.now(UTC) - timedelta(seconds=1),
            )
        with pytest.raises(DriverError, match="timezone"):
            omada.authorize(
                client_mac="AA-BB-CC-00-11-22",
                gateway_mac="10-27-F5-00-00-02",
                until=datetime(2030, 1, 1),  # noqa: DTZ001 - deliberately naive
            )

    def test_controller_refusal(self, controller):
        controller.auth_reply = (200, {"errorCode": -41501, "msg": "Client not found"}, [])
        with pytest.raises(DriverError, match="-41501"):
            client(V5, controller).authorize(
                client_mac="AA-BB-CC-00-11-22", gateway_mac="10-27-F5-00-00-02", until=LATER
            )


# --- HTTP ------------------------------------------------------------------------------------


class Reply:
    def __init__(self, status, body, cookies=()):
        self.status = status
        self._body = body
        self.headers = SimpleNamespace(get_all=lambda name: list(cookies))

    def read(self, limit):
        return self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestSend:
    def test_scheme_is_checked(self):
        omada = OmadaClient(V5)
        with pytest.raises(DriverError, match="https"):
            omada._send("GET", "file:///etc/passwd", headers={})

    def test_reply_and_cookies(self, monkeypatch):
        seen = {}

        def fake_urlopen(request, timeout, context):
            seen.update(data=request.data, context=context, timeout=timeout)
            return Reply(200, b'{"errorCode": 0}', ["TPOMADA_SESSIONID=a; Path=/"])

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        status, payload, cookies = OmadaClient(V5)._send(
            "POST", "https://omada.test/x", headers={}, body={"a": 1}
        )
        assert (status, payload, cookies) == (
            200,
            {"errorCode": 0},
            ["TPOMADA_SESSIONID=a; Path=/"],
        )
        assert json.loads(seen["data"]) == {"a": 1}
        assert seen["context"].verify_mode == ssl.CERT_REQUIRED and seen["timeout"] == 10

    def test_self_signed_certificate_only_when_allowed(self, monkeypatch):
        seen = {}

        def fake_urlopen(request, timeout, context):
            seen["context"] = context
            return Reply(200, b"{}")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        OmadaClient({**V5, "verify_tls": False})._send("GET", "https://omada.test/x", headers={})
        assert seen["context"].verify_mode == ssl.CERT_NONE
        assert seen["context"].check_hostname is False

    def test_http_error(self, monkeypatch):
        def fake_urlopen(request, timeout, context):
            raise urllib.error.HTTPError(
                request.full_url, 401, "No", {}, BytesIO(b'{"errorCode": 1}')
            )

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        assert OmadaClient(V5)._send("GET", "https://omada.test/x", headers={}) == (
            401,
            {"errorCode": 1},
            [],
        )

    def test_unreachable(self, monkeypatch):
        def fake_urlopen(request, timeout, context):
            raise urllib.error.URLError("refused")

        monkeypatch.setattr("urllib.request.urlopen", fake_urlopen)
        with pytest.raises(DriverError, match="unreachable"):
            OmadaClient(V5)._send("GET", "https://omada.test/x", headers={})


# --- driver -------------------------------------------------------------------------------------


def omada_device(business, location, config=V5):
    device = services.register_device(
        actor=None, business=business, location_id=location.id, name="Omada", vendor="omada"
    )
    if config is not None:
        device.api_password_enc = crypto.encrypt(
            json.dumps(validate_config(config)), context=f"device-api:{device.id}"
        )
        device.save()
    return device


class TestDriver:
    def test_registry_picks_the_driver_by_vendor(self, settings, hotspot):
        settings.DEVICE_DRIVER_MODE = "live"
        device = omada_device(hotspot.business, hotspot.location)
        assert isinstance(get_driver(device), OmadaDriver)
        assert isinstance(get_driver(hotspot.device), MikroTikDriver)

    def test_health_is_a_successful_operator_login(self, hotspot, controller, monkeypatch):
        device = omada_device(hotspot.business, hotspot.location)
        monkeypatch.setattr(
            OmadaDriver,
            "client_class",
            staticmethod(lambda config: OmadaClient(config, controller)),
        )
        result = OmadaDriver().check_health(device)
        assert result.ok and result.version == "Omada 5.15.20" and result.latency_ms is not None
        assert controller.calls[0].url.endswith("/api/v2/hotspot/login")

    def test_failed_login_is_unhealthy(self, hotspot, controller, monkeypatch):
        device = omada_device(hotspot.business, hotspot.location)
        controller.login_reply = (200, {"errorCode": -30109, "msg": "Invalid"}, [])
        monkeypatch.setattr(
            OmadaDriver,
            "client_class",
            staticmethod(lambda config: OmadaClient(config, controller)),
        )
        result = OmadaDriver().check_health(device)
        assert not result.ok and "-30109" in result.error

    def test_unconfigured_or_unreadable(self, hotspot):
        device = omada_device(hotspot.business, hotspot.location, config=None)
        assert "not configured" in OmadaDriver().check_health(device).error
        device.api_password_enc = "garbage"
        assert "could not be read" in OmadaDriver().check_health(device).error

    def test_only_health_is_offered(self, hotspot):
        device = omada_device(hotspot.business, hotspot.location)
        driver = OmadaDriver()
        assert driver.capabilities == frozenset({Capability.HEALTH})
        for call in (
            lambda: driver.list_active_sessions(device),
            lambda: driver.login_client(device, code="X", mac_address="", ip_address=""),
            lambda: driver.disconnect(device, username="X"),
        ):
            with pytest.raises(DriverError):
                call()


# --- registration and the settings API ------------------------------------------------------------


@pytest.fixture
def owner_api(api, hotspot):
    login(api, hotspot.owner)
    api.hotspot = hotspot
    return api


def devices_url(hotspot):
    return f"/api/v1/businesses/{hotspot.business.id}/devices"


def register_omada(owner_api):
    response = owner_api.post(
        devices_url(owner_api.hotspot),
        {
            "name": "Omada OC200",
            "location_id": str(owner_api.hotspot.location.id),
            "vendor": "omada",
        },
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()


class TestApi:
    def test_register_an_omada_controller(self, owner_api):
        body = register_omada(owner_api)
        assert body["vendor"] == "omada" and body["status"] == "pending_setup"

    def test_vendor_defaults_to_mikrotik_and_is_checked(self, owner_api):
        url = devices_url(owner_api.hotspot)
        location = str(owner_api.hotspot.location.id)
        assert (
            owner_api.post(url, {"name": "R", "location_id": location}, format="json").json()[
                "vendor"
            ]
            == "mikrotik"
        )
        bad = owner_api.post(
            url, {"name": "R", "location_id": location, "vendor": "cisco"}, format="json"
        )
        assert bad.status_code == 400

    def test_save_settings_encrypted_then_online(self, owner_api):
        device = register_omada(owner_api)
        response = owner_api.put(
            f"{devices_url(owner_api.hotspot)}/{device['id']}/omada-controller",
            {**V5, "verify_tls": False},
            format="json",
        )
        assert response.status_code == 200, response.json()
        assert response.json()["status"] == "online"  # the fake driver answers in tests
        assert "password" not in response.json()
        saved = NetworkDevice.all_objects.get(pk=device["id"])
        assert "op-secret" not in saved.api_password_enc
        stored = json.loads(
            crypto.decrypt(saved.api_password_enc, context=f"device-api:{saved.id}")
        )
        assert stored["password"] == "op-secret" and stored["verify_tls"] is False
        log = AuditLog.objects.get(action="device.omada_configured")
        assert "op-secret" not in json.dumps(log.details)

    def test_invalid_settings(self, owner_api):
        device = register_omada(owner_api)
        response = owner_api.put(
            f"{devices_url(owner_api.hotspot)}/{device['id']}/omada-controller",
            {**V5, "controller_url": "omada.test"},
            format="json",
        )
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "invalid_omada_settings"

    def test_only_for_omada_devices(self, owner_api):
        response = owner_api.put(
            f"{devices_url(owner_api.hotspot)}/{owner_api.hotspot.device.id}/omada-controller",
            V5,
            format="json",
        )
        assert response.status_code == 409 and response.json()["error"]["code"] == "wrong_vendor"

    def test_not_for_removed_devices(self, owner_api):
        device = register_omada(owner_api)
        owner_api.delete(f"{devices_url(owner_api.hotspot)}/{device['id']}")
        response = owner_api.put(
            f"{devices_url(owner_api.hotspot)}/{device['id']}/omada-controller", V5, format="json"
        )
        assert response.status_code == 409

    def test_no_setup_script_for_omada(self, owner_api):
        device = register_omada(owner_api)
        response = owner_api.post(f"{devices_url(owner_api.hotspot)}/{device['id']}/setup-script")
        assert response.status_code == 409 and response.json()["error"]["code"] == "not_for_vendor"

    def test_cashier_cannot_change_settings(self, api, hotspot, make_user):
        cashier = make_user()
        BusinessMember.objects.create(
            business=hotspot.business, user=cashier, role=BusinessMember.Role.CASHIER
        )
        device = omada_device(hotspot.business, hotspot.location, config=None)
        login(api, cashier)
        response = api.put(
            f"{devices_url(hotspot)}/{device.id}/omada-controller", V5, format="json"
        )
        assert response.status_code == 403

    def test_configured_controllers_are_health_checked(self, hotspot):
        unconfigured = omada_device(hotspot.business, hotspot.location, config=None)
        configured = omada_device(hotspot.business, hotspot.location)
        ids = set(services.devices_to_check().values_list("id", flat=True))
        assert configured.id in ids and unconfigured.id not in ids

    def test_omada_controllers_are_not_wireguard_peers(self, hotspot):
        device = omada_device(hotspot.business, hotspot.location)
        assert str(device.id) not in services.wireguard_peers(1)
