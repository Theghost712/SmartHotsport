"""Data security incidents and who was told (FR-172, SRS 10.2)."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel
from apps.tenancy.models import Business


class SecurityIncident(TimeStampedModel):
    class Severity(models.TextChoices):
        LOW = "low", "Low"
        MEDIUM = "medium", "Medium"
        HIGH = "high", "High"
        CRITICAL = "critical", "Critical"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        CONTAINED = "contained", "Contained"
        CLOSED = "closed", "Closed"

    title = models.CharField(max_length=160)
    description = models.TextField()
    severity = models.CharField(max_length=8, choices=Severity.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.OPEN)
    personal_data_involved = models.BooleanField(default=False)
    detected_at = models.DateTimeField()
    contained_at = models.DateTimeField(null=True, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    commission_notified_at = models.DateTimeField(null=True, blank=True)
    businesses = models.ManyToManyField(Business, blank=True, related_name="incidents")
    businesses_notified_at = models.DateTimeField(null=True, blank=True)
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )

    class Meta:
        db_table = "security_incidents"
        ordering = ["-detected_at"]
        constraints = [
            models.CheckConstraint(
                condition=Q(severity__in=["low", "medium", "high", "critical"]),
                name="security_incidents_severity_valid",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["open", "contained", "closed"]),
                name="security_incidents_status_valid",
            ),
            models.CheckConstraint(
                condition=~Q(status="closed") | Q(closed_at__isnull=False),
                name="security_incidents_closed_has_time",
            ),
        ]

    def __str__(self) -> str:
        return self.title
