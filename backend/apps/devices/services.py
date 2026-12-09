"""Router registration, set-up scripts, secret rotation, removal and health (SRS 3.4)."""

import hashlib
import json
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core import crypto
from apps.core.exceptions import ServiceError
from apps.locations.models import Location
from apps.notifications import services as notifications
from apps.tenancy.models import BusinessMember

from . import keys, setup_script
from .addressing import address_for, next_host_index
from .drivers import get_driver, omada
from .models import DeviceHealth, NetworkDevice

logger = logging.getLogger(__name__)


def _token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _api_context(device) -> str:
    return f"device-api:{device.id}"


def _script_context(device) -> str:
    return f"device-setup:{device.id}"


def get_device(business, device_id) -> NetworkDevice:
    device = (
        NetworkDevice.objects.for_business(business)
        .select_related("location")
        .filter(pk=device_id)
        .first()
    )
    if device is None:
        raise ServiceError("not_found", "Device not found.", status_code=404)
    return device


@transaction.atomic
def register_device(
    *,
    actor,
    business,
    location_id,
    name: str,
    vendor: str = NetworkDevice.Vendor.MIKROTIK,
    request=None,
) -> NetworkDevice:
    location = Location.objects.for_business(business).filter(pk=location_id).first()
    if location is None:
        raise ServiceError("unknown_location", "Location not found.", status_code=400)
    if vendor not in NetworkDevice.Vendor.values:
        raise ServiceError("unknown_vendor", "That router make is not supported.", status_code=400)
    index = next_host_index()
    device = NetworkDevice.objects.create(
        business=business,
        location=location,
        name=name,
        vendor=vendor,
        host_index=index,
        tunnel_ip=address_for(index, 1),
        tunnel_ip_secondary=address_for(index, 2),
    )
    audit.record(
        "device.registered",
        actor=actor,
        business=business,
        obj=device,
        request=request,
        details={
            "location_id": str(location.id),
            "tunnel_ip": device.tunnel_ip,
            "vendor": device.vendor,
        },
    )
    return device


@transaction.atomic
def configure_omada(*, actor, device: NetworkDevice, settings_in: dict, request=None):
    """Save an Omada controller's details, encrypted (docs/adr/0003).

    The caller then runs ``check_device`` to log in with them; a device whose check
    passes goes online and is checked like any other from then on.
    """
    device = NetworkDevice.all_objects.select_for_update().get(pk=device.pk)
    if device.status == NetworkDevice.Status.REMOVED:
        raise ServiceError("device_removed", "This device has been removed.", status_code=409)
    if device.vendor != NetworkDevice.Vendor.OMADA:
        raise ServiceError(
            "wrong_vendor", "This device is not an Omada controller.", status_code=409
        )
    try:
        clean = omada.validate_config(settings_in)
    except ValueError as exc:
        raise ServiceError("invalid_omada_settings", f"Check the Omada details: {exc}.") from exc
    device.api_password_enc = crypto.encrypt(json.dumps(clean), context=_api_context(device))
    device.save(update_fields=["api_password_enc", "updated_at"])
    audit.record(
        "device.omada_configured",
        actor=actor,
        business=device.business,
        obj=device,
        request=request,
        details={
            "controller_url": clean["controller_url"],
            "site": clean["site"],
            "version": clean["version"],
            "verify_tls": clean["verify_tls"],
        },
    )
    return device


def _set_radius_secret(device, secret: str | None) -> None:
    with connection.cursor() as cursor:
        if secret is None:
            cursor.execute(
                "UPDATE network_devices SET radius_secret_enc = NULL WHERE id = %s", [device.pk]
            )
        else:
            cursor.execute(
                "UPDATE network_devices SET radius_secret_enc = pgp_sym_encrypt(%s, %s)"
                " WHERE id = %s",
                [secret, settings.RADIUS_SECRET_KEY, device.pk],
            )


def radius_secret(device) -> str | None:
    """The router's RADIUS shared secret, for Disconnect and CoA requests."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT pgp_sym_decrypt(radius_secret_enc, %s) FROM network_devices WHERE id = %s",
            [settings.RADIUS_SECRET_KEY, device.pk],
        )
        row = cursor.fetchone()
    return row[0] if row else None


@transaction.atomic
def issue_setup_script(*, actor, device: NetworkDevice, request=None, rotation=False) -> dict:
    """New tunnel key, RADIUS secret and API password, shown only in the script (FR-139).

    The router's old key and secrets stop working as soon as the servers pick up the
    new peer list, so the router stays offline until the new script is run.
    """
    device = (
        NetworkDevice.all_objects.select_for_update().select_related("location").get(pk=device.pk)
    )
    if device.status == NetworkDevice.Status.REMOVED:
        raise ServiceError("device_removed", "This device has been removed.", status_code=409)
    if device.vendor != NetworkDevice.Vendor.MIKROTIK:
        raise ServiceError(
            "not_for_vendor",
            "Only MikroTik routers use a set-up script. Save the controller details instead.",
            status_code=409,
        )
    wg_private, wg_public = keys.wireguard_keypair()
    secret = keys.random_secret(32)
    api_password = keys.random_secret(24)
    token = secrets.token_urlsafe(32)
    script = setup_script.build(
        device, wg_private_key=wg_private, radius_secret=secret, api_password=api_password
    )
    expires_at = timezone.now() + timedelta(seconds=settings.DEVICE_SETUP_TOKEN_TTL_SECONDS)

    device.wg_public_key = wg_public
    device.api_password_enc = crypto.encrypt(api_password, context=_api_context(device))
    device.setup_token_hash = _token_hash(token)
    device.setup_token_expires_at = expires_at
    device.setup_script_enc = crypto.encrypt(script, context=_script_context(device))
    if rotation:
        device.status = NetworkDevice.Status.PENDING_SETUP
    device.save()
    _set_radius_secret(device, secret)
    audit.record(
        "device.secrets_rotated" if rotation else "device.setup_script_issued",
        actor=actor,
        business=device.business,
        obj=device,
        request=request,
    )
    return {
        "script": script,
        "fetch_command": setup_script.fetch_command(token),
        "expires_at": expires_at,
    }


@transaction.atomic
def take_setup_script(token: str) -> str | None:
    """The script for a one-time download link; the link then stops working."""
    device = (
        NetworkDevice.all_objects.select_for_update()
        .filter(
            setup_token_hash=_token_hash(token),
            setup_token_expires_at__gt=timezone.now(),
        )
        .exclude(status=NetworkDevice.Status.REMOVED)
        .first()
    )
    if device is None or not device.setup_script_enc:
        return None
    script = crypto.decrypt(device.setup_script_enc, context=_script_context(device))
    device.setup_script_enc = ""
    device.setup_token_hash = ""
    device.setup_token_expires_at = None
    device.save(update_fields=["setup_script_enc", "setup_token_hash", "setup_token_expires_at"])
    audit.record("device.setup_script_downloaded", business=device.business, obj=device)
    return script


@transaction.atomic
def remove_device(*, actor, device: NetworkDevice, request=None) -> NetworkDevice:
    """Revoke the tunnel key and secrets (FR-034). Addresses are kept, never reused."""
    device = NetworkDevice.all_objects.select_for_update().get(pk=device.pk)
    if device.status == NetworkDevice.Status.REMOVED:
        return device
    device.status = NetworkDevice.Status.REMOVED
    device.wg_public_key = ""
    device.api_password_enc = ""
    device.setup_script_enc = ""
    device.setup_token_hash = ""
    device.setup_token_expires_at = None
    device.removed_at = timezone.now()
    device.save()
    _set_radius_secret(device, None)
    audit.record(
        "device.removed", actor=actor, business=device.business, obj=device, request=request
    )
    return device


def _owner_phones(business_id) -> list[str]:
    return list(
        BusinessMember.objects.for_business(business_id)
        .filter(role=BusinessMember.Role.OWNER, user__is_active=True)
        .values_list("user__phone", flat=True)
    )


def check_device(device: NetworkDevice) -> DeviceHealth:
    """One health check (FR-141): offline after 3 misses, owners told (FR-031)."""
    result = get_driver(device).check_health(device)
    now = timezone.now()
    with transaction.atomic():
        device = (
            NetworkDevice.all_objects.select_for_update()
            .select_related("location")
            .get(pk=device.pk)
        )
        record = DeviceHealth.objects.create(
            business_id=device.business_id,
            device=device,
            checked_at=now,
            ok=result.ok,
            latency_ms=result.latency_ms,
            active_sessions=result.active_sessions,
            routeros_version=result.version,
            error=result.error[:255],
        )
        previous = device.status
        device.last_check_at = now
        if result.ok:
            device.missed_checks = 0
            device.last_seen_at = now
            device.status = NetworkDevice.Status.ONLINE
            if result.version:
                device.routeros_version = result.version
        else:
            device.missed_checks = min(device.missed_checks + 1, 1000)
            if (
                previous == NetworkDevice.Status.ONLINE
                and device.missed_checks >= settings.DEVICE_OFFLINE_AFTER_MISSES
            ):
                device.status = NetworkDevice.Status.OFFLINE
        device.save(
            update_fields=[
                "last_check_at",
                "missed_checks",
                "last_seen_at",
                "status",
                "routeros_version",
                "updated_at",
            ]
        )
        if previous != device.status and {previous, device.status} == {"online", "offline"}:
            _notify_status_change(device, went_offline=device.status == "offline", at=now)
    return record


def _notify_status_change(device: NetworkDevice, *, went_offline: bool, at) -> None:
    audit.record(
        "device.offline" if went_offline else "device.online",
        business=device.business,
        obj=device,
    )
    stamp = int(at.timestamp())
    if went_offline:
        body = (
            f"SmartHotspot: kifaa '{device.name}' ({device.location.name}) hakipatikani tangu"
            f" {timezone.localtime(at):%H:%M}. Device offline."
        )
    else:
        body = f"SmartHotspot: kifaa '{device.name}' kimerudi hewani. Device back online."
    notifications.notice(
        device.business_id,
        code="device_offline" if went_offline else "device_online",
        text=f"{device.name} ({device.location.name}) "
        + ("went offline" if went_offline else "is back online"),
        level="warning" if went_offline else "info",
        link="devices",
    )
    for phone in _owner_phones(device.business_id):
        notifications.queue_message(
            channel="sms",
            recipient=phone,
            body=body,
            idempotency_key=f"device-{'offline' if went_offline else 'online'}:{device.id}:"
            f"{stamp}:{phone}",
            business=device.business,
        )


def devices_to_check():
    """Devices that can answer: not removed, and set up (tunnel key or saved settings)."""
    return NetworkDevice.all_objects.exclude(status=NetworkDevice.Status.REMOVED).exclude(
        status=NetworkDevice.Status.PENDING_SETUP, wg_public_key="", api_password_enc=""
    )


def wireguard_peers(server_number: int) -> str:
    """``[Peer]`` sections for a server's WireGuard interface (``wg syncconf``)."""
    blocks = []
    rows = (
        NetworkDevice.all_objects.exclude(status=NetworkDevice.Status.REMOVED)
        .exclude(wg_public_key="")
        .order_by("host_index")
        .values_list("id", "wg_public_key", "host_index")
    )
    for device_id, public_key, index in rows:
        blocks.append(
            f"# device {device_id}\n[Peer]\nPublicKey = {public_key}\n"
            f"AllowedIPs = {address_for(index, server_number)}/32\n"
        )
    return "\n".join(blocks)
