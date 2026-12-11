"""Plans and each business's subscription (SRS 3.14, SDD 5.2: plans, subscriptions).

During the pilot the Super Administrator sets plans and paid-up dates by hand
(FR-125); automated billing comes later (FR-124, FR-128).
"""

from django.db import models
from django.db.models import F, Q
from django.utils import timezone

from apps.core.models import TimeStampedModel
from apps.tenancy.models import Business, TenantScopedModel


class Plan(TimeStampedModel):
    name = models.CharField(max_length=60, unique=True)
    price_tzs_month = models.BigIntegerField()
    max_locations = models.PositiveIntegerField(null=True, blank=True)
    max_devices = models.PositiveIntegerField(null=True, blank=True)
    sms_included_month = models.PositiveIntegerField(default=0)
    is_active = models.BooleanField(default=True)

    class Meta:
        db_table = "plans"
        ordering = ["price_tzs_month"]
        constraints = [
            models.CheckConstraint(
                condition=Q(price_tzs_month__gte=0), name="plans_price_not_negative"
            )
        ]


class Subscription(TenantScopedModel):
    class State(models.TextChoices):
        ACTIVE = "active", "Active"
        GRACE = "grace", "In grace period"
        EXPIRED = "expired", "Expired"

    business = models.OneToOneField(Business, on_delete=models.PROTECT, related_name="subscription")
    plan = models.ForeignKey(Plan, on_delete=models.PROTECT, related_name="subscriptions")
    period_end = models.DateTimeField()
    grace_end = models.DateTimeField()
    grace_notified_at = models.DateTimeField(null=True, blank=True)
    expiry_notified_at = models.DateTimeField(null=True, blank=True)
    note = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "subscriptions"
        constraints = [
            models.CheckConstraint(
                condition=Q(grace_end__gte=F("period_end")), name="subscriptions_grace_after_end"
            )
        ]

    def state(self, at=None) -> str:
        at = at or timezone.now()
        if at < self.period_end:
            return self.State.ACTIVE
        if at < self.grace_end:
            return self.State.GRACE
        return self.State.EXPIRED
