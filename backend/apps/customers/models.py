"""People who buy at a business's hotspot, and their consents (SDD 5.2, FR-095 to FR-100)."""

from django.db import models
from django.db.models import Q

from apps.core.models import UUIDModel
from apps.tenancy.models import Business, TenantScopedModel


class Customer(TenantScopedModel):
    """One mobile money number at one business. Created by the first purchase."""

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="customers")
    # Null once the customer's personal data has been deleted (FR-170).
    phone = models.CharField(max_length=16, null=True, blank=True)  # noqa: DJ001
    blocked_at = models.DateTimeField(null=True, blank=True)
    block_reason = models.CharField(max_length=200, blank=True)
    data_deleted_at = models.DateTimeField(null=True, blank=True)
    last_purchase_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "customers"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "phone"],
                condition=Q(phone__isnull=False),
                name="customers_business_phone_unique",
            ),
            models.CheckConstraint(
                condition=Q(phone__isnull=True) | Q(phone__regex=r"^\+[1-9][0-9]{7,14}$"),
                name="customers_phone_e164",
            ),
            models.CheckConstraint(
                condition=Q(phone__isnull=False) | Q(data_deleted_at__isnull=False),
                name="customers_phone_only_missing_after_deletion",
            ),
        ]
        indexes = [models.Index(fields=["business", "-created_at"], name="customers_business_new")]

    @property
    def is_blocked(self) -> bool:
        return self.blocked_at is not None


class Consent(UUIDModel):
    """What a customer agreed to, and when (FR-169). Never edited."""

    class Purpose(models.TextChoices):
        PURCHASE = "purchase", "Process the purchase and send the code by SMS"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    customer = models.ForeignKey(Customer, on_delete=models.PROTECT, related_name="consents")
    purpose = models.CharField(max_length=20, choices=Purpose.choices)
    policy_version = models.CharField(max_length=20)
    given_at = models.DateTimeField()

    class Meta:
        db_table = "consents"
        ordering = ["given_at"]
        indexes = [models.Index(fields=["customer"], name="consents_customer")]


class BlockedDevice(TenantScopedModel):
    """A phone blocked by its MAC address at one business (FR-099).

    FreeRADIUS refuses it through radius_device_locked() on both servers, and the portal
    refuses to sell to it, so a block works even when Django is down.
    """

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    mac = models.CharField(max_length=17)
    reason = models.CharField(max_length=200, blank=True)
    blocked_by = models.ForeignKey(
        "accounts.User", on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        db_table = "blocked_devices"
        ordering = ["-created_at"]
        constraints = [
            models.UniqueConstraint(fields=["business", "mac"], name="blocked_devices_once"),
            models.CheckConstraint(
                condition=Q(mac__regex=r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$"),
                name="blocked_devices_mac_format",
            ),
        ]

    def __str__(self) -> str:
        return self.mac
