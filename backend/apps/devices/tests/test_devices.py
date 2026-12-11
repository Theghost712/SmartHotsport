import base64
import ipaddress
import shutil
import subprocess

import pytest
from django.db import connection

from apps.audit.models import AuditLog
from apps.devices import services
from apps.devices.drivers.fake import FakeDriver
from apps.devices.models import NetworkDevice
from apps.notifications.models import OutboxMessage
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db


@pytest.fixture
def owner_client(api, make_business, make_location):
    business = make_business()
    login(api, BusinessMember.objects.for_business(business).get().user)
    api.business = business
    api.location = make_location(business)
    return api


def register(client, name="Router 1"):
    response = client.post(
        f"/api/v1/businesses/{client.business.id}/devices",
        {"name": name, "location_id": str(client.location.id)},
        format="json",
    )
    assert response.status_code == 201, response.json()
    return response.json()


def test_register_gives_matching_addresses_on_both_tunnels(owner_client):
    first = register(owner_client, "A")
    second = register(owner_client, "B")
    for device in (first, second):
        one = ipaddress.IPv4Address(device["tunnel_ip"])
        two = ipaddress.IPv4Address(device["tunnel_ip_secondary"])
        assert one in ipaddress.IPv4Network("10.88.0.0/16")
        assert two in ipaddress.IPv4Network("10.89.0.0/16")
        assert int(one) & 0xFFFF == int(two) & 0xFFFF
        assert int(one) & 0xFF not in (0, 255)
    assert first["tunnel_ip"] != second["tunnel_ip"]
    assert first["status"] == "pending_setup"
    assert "health" in first["capabilities"]


def test_setup_script_contains_tunnels_radius_and_portal(owner_client, settings):
    settings.WIREGUARD_SERVERS[0]["public_key"] = "S1" + "A" * 42
    device = register(owner_client)
    response = owner_client.post(
        f"/api/v1/businesses/{owner_client.business.id}/devices/{device['id']}/setup-script"
    )
    assert response.status_code == 200
    assert response["Cache-Control"] == "no-store"
    body = response.json()
    script = body["script"]
    assert f"address={device['tunnel_ip']}/16" in script
    assert f"address={device['tunnel_ip_secondary']}/16" in script
    assert "allowed-address=10.88.0.1/32" in script
    assert "allowed-address=10.89.0.1/32" in script
    assert "use-radius=yes" in script and "radius-interim-update=5m" in script
    assert "/radius incoming set accept=yes port=1700" in script
    assert f"/p/{owner_client.location.id}/router-login.html" in script
    assert "walled-garden add dst-host=localhost" in script
    assert body["fetch_command"].startswith('/tool fetch url="http://localhost:8000/d/setup/')
    assert AuditLog.objects.filter(action="device.setup_script_issued").exists()


def test_secrets_are_encrypted_and_public_key_matches(owner_client):
    device_id = register(owner_client)["id"]
    script = owner_client.post(
        f"/api/v1/businesses/{owner_client.business.id}/devices/{device_id}/setup-script"
    ).json()["script"]
    private_key = script.split('private-key="')[1].split('"')[0]
    radius_secret = script.split('secret="')[1].split('"')[0]
    api_password = script.split('password="')[1].split('"')[0]
    device = NetworkDevice.all_objects.get(pk=device_id)
    assert radius_secret.encode() not in bytes(device.radius_secret_enc)
    assert api_password not in device.api_password_enc
    assert services.radius_secret(device) == radius_secret
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT radius_client_secret(%s, 'dev-radius-secret-key')", [device.tunnel_ip]
        )
        assert cursor.fetchone()[0] == radius_secret
    assert len(base64.b64decode(device.wg_public_key)) == 32
    if shutil.which("wg"):
        derived = (
            subprocess.run(  # noqa: S603
                ["wg", "pubkey"],  # noqa: S607
                input=private_key.encode(),
                capture_output=True,
                check=True,
            )
            .stdout.decode()
            .strip()
        )
        assert derived == device.wg_public_key


def test_download_link_works_once(owner_client, client):
    device_id = register(owner_client)["id"]
    command = owner_client.post(
        f"/api/v1/businesses/{owner_client.business.id}/devices/{device_id}/setup-script"
    ).json()["fetch_command"]
    path = command.split("http://localhost:8000")[1].split('"')[0]
    first = client.get(path)
    assert first.status_code == 200
    assert b"/interface wireguard add" in first.content
    assert client.get(path).status_code == 404


def test_rotation_issues_new_secrets_and_waits_for_setup(owner_client, hotspot):
    old_secret = "old"
    services._set_radius_secret(hotspot.device, old_secret)
    result = services.issue_setup_script(actor=hotspot.owner, device=hotspot.device, rotation=True)
    hotspot.device.refresh_from_db()
    assert hotspot.device.status == "pending_setup"
    assert services.radius_secret(hotspot.device) != old_secret
    assert services.radius_secret(hotspot.device) in result["script"]
    assert AuditLog.objects.filter(action="device.secrets_rotated").exists()


def test_remove_revokes_everything(owner_client):
    device_id = register(owner_client)["id"]
    url = f"/api/v1/businesses/{owner_client.business.id}/devices/{device_id}"
    owner_client.post(f"{url}/setup-script")
    assert owner_client.delete(url).status_code == 204
    device = NetworkDevice.all_objects.get(pk=device_id)
    assert device.status == "removed"
    assert device.wg_public_key == "" and device.api_password_enc == ""
    assert services.radius_secret(device) is None
    assert owner_client.get(f"/api/v1/businesses/{owner_client.business.id}/devices").json() == []
    assert str(device_id) not in services.wireguard_peers(1)


def test_offline_after_three_misses_then_back_online(hotspot):
    FakeDriver.unreachable = {str(hotspot.device.id)}
    try:
        for _ in range(2):
            services.check_device(hotspot.device)
        hotspot.device.refresh_from_db()
        assert hotspot.device.status == "online"
        services.check_device(hotspot.device)
        hotspot.device.refresh_from_db()
        assert hotspot.device.status == "offline"
        assert OutboxMessage.objects.filter(recipient=hotspot.owner.phone).count() == 1
    finally:
        FakeDriver.unreachable = set()
    services.check_device(hotspot.device)
    hotspot.device.refresh_from_db()
    assert hotspot.device.status == "online"
    assert hotspot.device.routeros_version.startswith("7.")
    assert OutboxMessage.objects.filter(recipient=hotspot.owner.phone).count() == 2
    assert hotspot.device.health.count() == 4


def test_wireguard_peers_lists_active_routers(hotspot):
    text = services.wireguard_peers(2)
    assert f"AllowedIPs = {hotspot.device.tunnel_ip_secondary}/32" in text
    assert "PublicKey = " + "x" * 44 in text


def test_viewer_cannot_see_devices(api, hotspot, make_user, add_member):
    viewer = make_user()
    add_member(hotspot.business, viewer, BusinessMember.Role.VIEWER)
    login(api, viewer)
    assert api.get(f"/api/v1/businesses/{hotspot.business.id}/devices").status_code == 403
