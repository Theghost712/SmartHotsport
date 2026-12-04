from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.catalog.models import Package
from apps.core.models import UUIDModel
from apps.tenancy.models import Business, TenantScopedModel

STATUSES = [
    "available",
    "reserved",
    "allocated",
    "sold",
    "active",
    "used",
    "expired",
    "suspended",
    "refunded",
    "cancelled",
]


class VoucherBatch(TenantScopedModel):
    """A run of generated vouchers for printing (FR-047, FR-048)."""

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name="batches")
    quantity = models.PositiveIntegerField()
    note = models.CharField(max_length=120, blank=True)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        db_table = "voucher_batches"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(quantity__gte=1) & Q(quantity__lte=5000),
                name="voucher_batches_quantity_range",
            )
        ]


class Voucher(TenantScopedModel):
    """The single credential for internet access (SRS 3.6).

    The code is the RADIUS username and password (SDD D-04). Status changes are
    checked and recorded by a database trigger (FR-147, FR-056); see migration 0002.
    """

    class Status(models.TextChoices):
        AVAILABLE = "available", "Available"
        RESERVED = "reserved", "Reserved"
        ALLOCATED = "allocated", "Allocated"
        SOLD = "sold", "Sold"
        ACTIVE = "active", "Active"
        USED = "used", "Used"
        EXPIRED = "expired", "Expired"
        SUSPENDED = "suspended", "Suspended"
        REFUNDED = "refunded", "Refunded"
        CANCELLED = "cancelled", "Cancelled"

    class Channel(models.TextChoices):
        ONLINE = "online", "Online"
        AGENT = "agent", "Agent"
        PRINTED = "printed", "Printed"
        MANUAL = "manual", "Manual"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="vouchers")
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name="vouchers")
    batch = models.ForeignKey(
        VoucherBatch, on_delete=models.PROTECT, null=True, blank=True, related_name="vouchers"
    )
    code = models.CharField(max_length=12, unique=True)
    status = models.CharField(max_length=10, choices=Status.choices)
    status_before_suspension = models.CharField(max_length=10, blank=True)
    # Null until the voucher is sold: printed stock gets its channel at first login.
    channel = models.CharField(  # noqa: DJ001
        max_length=8, choices=Channel.choices, null=True, blank=True
    )
    terms = models.JSONField()
    sold_at = models.DateTimeField(null=True, blank=True)
    first_login_at = models.DateTimeField(null=True, blank=True)
    expires_at = models.DateTimeField(null=True, blank=True)
    activation_deadline_at = models.DateTimeField(null=True, blank=True)
    used_seconds = models.BigIntegerField(default=0)
    used_bytes = models.BigIntegerField(default=0)
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        db_table = "vouchers"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business", "status"], name="vouchers_business_status"),
            models.Index(fields=["business", "-created_at"], name="vouchers_business_created"),
        ]
        constraints = [
            models.CheckConstraint(condition=Q(status__in=STATUSES), name="vouchers_status_valid"),
            models.CheckConstraint(
                condition=Q(channel__isnull=True)
                | Q(channel__in=["online", "agent", "printed", "manual"]),
                name="vouchers_channel_valid",
            ),
            models.CheckConstraint(
                condition=Q(code__regex=r"^[2-9A-HJKMNP-Z]{8,12}$"), name="vouchers_code_alphabet"
            ),
            models.CheckConstraint(
                condition=Q(used_seconds__gte=0) & Q(used_bytes__gte=0),
                name="vouchers_usage_not_negative",
            ),
        ]

    def __str__(self) -> str:
        return self.code


class VoucherEvent(UUIDModel):
    """Append-only status history of a voucher (FR-056). Written by a trigger."""

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    voucher = models.ForeignKey(Voucher, on_delete=models.PROTECT, related_name="events")
    from_status = models.CharField(max_length=10, blank=True)
    to_status = models.CharField(max_length=10)
    reason = models.CharField(max_length=60)
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField()

    class Meta:
        db_table = "voucher_events"
        ordering = ["created_at"]
        indexes = [models.Index(fields=["voucher", "created_at"], name="voucher_events_voucher")]
