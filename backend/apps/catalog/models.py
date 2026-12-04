from django.db import models
from django.db.models import F, Q

from apps.locations.models import Location
from apps.tenancy.models import Business, TenantScopedModel


class Package(TenantScopedModel):
    """What a customer buys: time, data, speed and device limits (FR-035 to FR-043)."""

    class TimeCounting(models.TextChoices):
        CONNECTED = "connected", "Connected time"
        ELAPSED = "elapsed", "Elapsed time"

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"
        ARCHIVED = "archived", "Archived"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="packages")
    name = models.CharField(max_length=80)
    description = models.CharField(max_length=255, blank=True)
    price_tzs = models.BigIntegerField()
    currency = models.CharField(max_length=3, default="TZS")
    # Null usage means the whole validity period may be used.
    usage_seconds = models.BigIntegerField(null=True, blank=True)
    time_counting = models.CharField(max_length=10, choices=TimeCounting.choices)
    validity_seconds = models.BigIntegerField()
    activation_deadline_days = models.PositiveIntegerField(default=90)
    # Null data limit means unlimited data, bounded by time and speed (FR-040).
    data_limit_bytes = models.BigIntegerField(null=True, blank=True)
    download_kbps = models.PositiveIntegerField()
    upload_kbps = models.PositiveIntegerField()
    device_limit = models.PositiveSmallIntegerField(default=1)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)
    locations = models.ManyToManyField(
        Location, through="PackageLocation", related_name="packages", blank=True
    )

    class Meta:
        db_table = "packages"
        ordering = ["price_tzs", "name"]
        constraints = [
            models.CheckConstraint(condition=Q(price_tzs__gt=0), name="packages_price_positive"),
            # BR-017: every package is bounded in time.
            models.CheckConstraint(
                condition=Q(validity_seconds__gt=0), name="packages_validity_positive"
            ),
            models.CheckConstraint(
                condition=Q(usage_seconds__isnull=True)
                | (Q(usage_seconds__gt=0) & Q(usage_seconds__lte=F("validity_seconds"))),
                name="packages_usage_within_validity",
            ),
            models.CheckConstraint(
                condition=Q(data_limit_bytes__isnull=True) | Q(data_limit_bytes__gt=0),
                name="packages_data_limit_positive",
            ),
            models.CheckConstraint(
                condition=Q(download_kbps__gt=0) & Q(upload_kbps__gt=0),
                name="packages_speed_positive",
            ),
            models.CheckConstraint(
                condition=Q(device_limit__gte=1) & Q(device_limit__lte=10),
                name="packages_device_limit_range",
            ),
            models.CheckConstraint(
                condition=Q(activation_deadline_days__gte=1), name="packages_deadline_positive"
            ),
            models.CheckConstraint(
                condition=Q(time_counting__in=["connected", "elapsed"]),
                name="packages_time_counting_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive", "archived"]),
                name="packages_status_valid",
            ),
            models.CheckConstraint(condition=Q(currency="TZS"), name="packages_currency_tzs"),
        ]

    def __str__(self) -> str:
        return self.name

    def terms(self) -> dict:
        """The terms copied onto a voucher when it is created (FR-143, BR-018)."""
        return {
            "package_name": self.name,
            "price_tzs": self.price_tzs,
            "currency": self.currency,
            "usage_seconds": self.usage_seconds,
            "time_counting": self.time_counting,
            "validity_seconds": self.validity_seconds,
            "activation_deadline_days": self.activation_deadline_days,
            "data_limit_bytes": self.data_limit_bytes,
            "download_kbps": self.download_kbps,
            "upload_kbps": self.upload_kbps,
            "device_limit": self.device_limit,
        }


class PackageLocation(TenantScopedModel):
    """Where a package is offered (FR-042)."""

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    package = models.ForeignKey(Package, on_delete=models.CASCADE, related_name="offers")
    location = models.ForeignKey(Location, on_delete=models.CASCADE, related_name="offers")

    class Meta:
        db_table = "package_locations"
        constraints = [
            models.UniqueConstraint(
                fields=["package", "location"], name="package_locations_unique"
            ),
        ]
