from django.db import models
from django.db.models import Q

from apps.core.models import UUIDModel


class OutboxMessage(UUIDModel):
    """A message waiting to be sent (SDD decision D-13, the outbox pattern).

    It is written in the same transaction as the change that causes it, so a message
    is never lost or sent twice when a request fails halfway. The body is encrypted
    because it can hold one-time codes.
    """

    class Channel(models.TextChoices):
        SMS = "sms", "SMS"
        EMAIL = "email", "Email"

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SENT = "sent", "Sent"
        FAILED = "failed", "Failed"

    business = models.ForeignKey(
        "tenancy.Business",
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="outbox_messages",
    )
    channel = models.CharField(max_length=8, choices=Channel.choices)
    recipient = models.CharField(max_length=254)
    body_enc = models.TextField()
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    sent_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    provider_message_id = models.CharField(max_length=128, blank=True)
    idempotency_key = models.CharField(max_length=128, unique=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "outbox_messages"
        constraints = [
            models.CheckConstraint(
                condition=Q(channel__in=["sms", "email"]), name="outbox_channel_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending", "sent", "failed"]), name="outbox_status_valid"
            ),
        ]
        indexes = [
            models.Index(
                fields=["next_attempt_at"],
                condition=Q(status="pending"),
                name="outbox_pending_due",
            ),
        ]

    def __str__(self) -> str:
        return f"{self.channel} {self.status} {self.idempotency_key}"


class SmsUsage(models.Model):
    """SMS sent per business per month (FR-167), kept after old outbox rows are removed.

    Messages with no business (sign-up codes, platform notices) are counted under a
    null business, which is the platform's own cost.
    """

    business = models.ForeignKey(
        "tenancy.Business", on_delete=models.PROTECT, null=True, related_name="+"
    )
    month = models.DateField()
    sent = models.PositiveIntegerField(default=0)

    class Meta:
        db_table = "sms_usage"
        ordering = ["-month"]
        constraints = [
            models.UniqueConstraint(
                fields=["business", "month"], name="sms_usage_once", nulls_distinct=False
            )
        ]

    def __str__(self) -> str:
        return f"{self.month:%Y-%m}: {self.sent}"


class Notice(models.Model):
    """An in-app notice on a business's dashboard (FR-123): the third channel beside SMS
    and email. One per event; read state is shared by the business's staff."""

    class Level(models.TextChoices):
        INFO = "info", "Information"
        WARNING = "warning", "Needs attention"
        DANGER = "danger", "Urgent"

    id = models.BigAutoField(primary_key=True)
    business = models.ForeignKey("tenancy.Business", on_delete=models.CASCADE, related_name="+")
    level = models.CharField(max_length=8, choices=Level.choices, default=Level.INFO)
    code = models.CharField(max_length=40)
    text = models.CharField(max_length=300)
    link = models.CharField(max_length=60, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "notices"
        ordering = ["-created_at"]
        indexes = [models.Index(fields=["business", "-created_at"], name="notices_business_new")]
        constraints = [
            models.CheckConstraint(
                condition=models.Q(level__in=["info", "warning", "danger"]),
                name="notices_level_valid",
            )
        ]

    def __str__(self) -> str:
        return self.text
