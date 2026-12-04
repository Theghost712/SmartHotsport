from django.db import models
from django.db.models import Q

from apps.tenancy.models import Business, TenantScopedModel


class Location(TenantScopedModel):
    """A hotspot site: one or more routers serving customers (FR-016 to FR-021)."""

    class Status(models.TextChoices):
        ACTIVE = "active", "Active"
        INACTIVE = "inactive", "Inactive"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="locations")
    name = models.CharField(max_length=120)
    address = models.CharField(max_length=255)
    description = models.TextField(blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.ACTIVE)

    class Meta:
        db_table = "locations"
        ordering = ["name"]
        constraints = [
            models.UniqueConstraint(fields=["business", "name"], name="locations_name_unique"),
            models.CheckConstraint(
                condition=Q(status__in=["active", "inactive"]), name="locations_status_valid"
            ),
        ]

    def __str__(self) -> str:
        return self.name
