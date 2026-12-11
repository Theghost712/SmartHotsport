from django.db import models
from django.db.models import Q

from apps.core.models import UUIDModel
from apps.locations.models import Location
from apps.tenancy.models import Business, TenantScopedModel


class NetworkDevice(TenantScopedModel):
    """A router at a hotspot location (SRS 3.4, SDD 5.2 and 6.4).

    Each device has one address on each server's tunnel network with the same host
    part (``host_index``), so 10.88.4.17 and 10.89.4.17 are the same router.
    ``radius_secret_enc`` is encrypted with pgcrypto because FreeRADIUS must read it
    (docs/adr/0001); the API password is encrypted by ``apps.core.crypto``.
    """

    class Vendor(models.TextChoices):
        MIKROTIK = "mikrotik", "MikroTik"
        OMADA = "omada", "TP-Link Omada"

    class Status(models.TextChoices):
        PENDING_SETUP = "pending_setup", "Waiting for set-up"
        ONLINE = "online", "Online"
        OFFLINE = "offline", "Offline"
        REMOVED = "removed", "Removed"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="devices")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="devices")
    name = models.CharField(max_length=80)
    vendor = models.CharField(max_length=10, choices=Vendor.choices, default=Vendor.MIKROTIK)
    status = models.CharField(max_length=14, choices=Status.choices, default=Status.PENDING_SETUP)
    host_index = models.PositiveIntegerField(unique=True)
    tunnel_ip = models.GenericIPAddressField(protocol="IPv4", unique=True)
    tunnel_ip_secondary = models.GenericIPAddressField(protocol="IPv4", unique=True)
    wg_public_key = models.CharField(max_length=64, blank=True)
    radius_secret_enc = models.BinaryField(null=True, editable=False)
    api_password_enc = models.TextField(blank=True)
    routeros_version = models.CharField(max_length=40, blank=True)
    last_seen_at = models.DateTimeField(null=True, blank=True)
    last_check_at = models.DateTimeField(null=True, blank=True)
    missed_checks = models.PositiveSmallIntegerField(default=0)
    setup_token_hash = models.CharField(max_length=64, blank=True, db_index=True)
    setup_token_expires_at = models.DateTimeField(null=True, blank=True)
    setup_script_enc = models.TextField(blank=True)
    removed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "network_devices"
        ordering = ["name"]
        indexes = [models.Index(fields=["business", "status"], name="devices_business_status")]
        constraints = [
            models.CheckConstraint(
                condition=Q(vendor__in=["mikrotik", "omada"]), name="devices_vendor_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending_setup", "online", "offline", "removed"]),
                name="devices_status_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.name


class DeviceHealth(UUIDModel):
    """One row per health check; kept 6 months (SDD 5.2, SRS 4.7)."""

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    device = models.ForeignKey(NetworkDevice, on_delete=models.CASCADE, related_name="health")
    checked_at = models.DateTimeField()
    ok = models.BooleanField()
    latency_ms = models.PositiveIntegerField(null=True)
    active_sessions = models.PositiveIntegerField(null=True)
    routeros_version = models.CharField(max_length=40, blank=True)
    error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "device_health"
        ordering = ["-checked_at"]
        indexes = [models.Index(fields=["device", "-checked_at"], name="device_health_device")]
