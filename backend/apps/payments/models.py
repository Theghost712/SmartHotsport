"""Merchant accounts, payments, payment events, refunds, activation jobs and
reconciliation (SDD 5.2, 7.1 to 7.5)."""

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.catalog.models import Package
from apps.core.models import UUIDModel
from apps.customers.models import Customer
from apps.locations.models import Location
from apps.tenancy.models import Business, TenantScopedModel
from apps.vouchers.models import Voucher

FINAL_WITH_VOUCHER = ["successful", "refunded", "reversed"]


class MerchantAccount(TenantScopedModel):
    """The business's own account with the aggregator (payment model A, FR-156)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Waiting for verification"
        VERIFIED = "verified", "Verified"
        DISABLED = "disabled", "Disabled"

    business = models.OneToOneField(
        Business, on_delete=models.PROTECT, related_name="merchant_account"
    )
    provider = models.CharField(max_length=32)
    external_merchant_id = models.CharField(max_length=120)
    credentials_enc = models.TextField()
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    verified_at = models.DateTimeField(null=True, blank=True)
    last_error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "merchant_accounts"
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "verified", "disabled"]),
                name="merchant_accounts_status_valid",
            ),
            models.CheckConstraint(
                condition=~Q(status="verified") | Q(verified_at__isnull=False),
                name="merchant_accounts_verified_has_time",
            ),
        ]


class Payment(TenantScopedModel):
    """One mobile money purchase from the portal (FR-070 to FR-077)."""

    class Status(models.TextChoices):
        INITIATED = "initiated", "Initiated"
        PENDING = "pending", "Waiting for the customer"
        SUCCESSFUL = "successful", "Successful"
        FAILED = "failed", "Failed"
        EXPIRED = "expired", "Expired"
        REVERSED = "reversed", "Reversed"
        REFUNDED = "refunded", "Refunded"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="payments")
    reference = models.CharField(max_length=20, unique=True)
    provider = models.CharField(max_length=32)
    provider_ref = models.CharField(max_length=120, blank=True)
    msisdn = models.CharField(max_length=16)
    customer = models.ForeignKey(
        Customer, on_delete=models.PROTECT, null=True, related_name="payments"
    )
    amount_tzs = models.BigIntegerField()
    package = models.ForeignKey(Package, on_delete=models.PROTECT, related_name="payments")
    location = models.ForeignKey(Location, on_delete=models.PROTECT, related_name="payments")
    device_id = models.UUIDField(null=True, blank=True)
    client_mac = models.CharField(max_length=17, blank=True)
    client_ip = models.GenericIPAddressField(null=True, blank=True)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.INITIATED)
    failure_reason = models.CharField(max_length=200, blank=True)
    voucher = models.OneToOneField(
        Voucher, on_delete=models.PROTECT, null=True, blank=True, related_name="payment"
    )
    portal_token_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    confirmed_by = models.CharField(max_length=16, blank=True)
    needs_review = models.BooleanField(default=False)
    review_note = models.CharField(max_length=200, blank=True)

    class Meta:
        db_table = "payments"
        ordering = ["-created_at"]
        indexes = [
            models.Index(fields=["business", "-created_at"], name="payments_business_new"),
            models.Index(fields=["business", "status"], name="payments_business_status"),
            models.Index(
                fields=["expires_at"],
                condition=Q(status__in=["initiated", "pending"]),
                name="payments_open_expiry",
            ),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    status__in=[
                        "initiated",
                        "pending",
                        "successful",
                        "failed",
                        "expired",
                        "reversed",
                        "refunded",
                    ]
                ),
                name="payments_status_valid",
            ),
            models.CheckConstraint(condition=Q(amount_tzs__gt=0), name="payments_amount_positive"),
            # A voucher exists exactly when the money arrived (SDD 11.2).
            models.CheckConstraint(
                condition=(Q(status__in=FINAL_WITH_VOUCHER) & Q(voucher__isnull=False))
                | (~Q(status__in=FINAL_WITH_VOUCHER) & Q(voucher__isnull=True)),
                name="payments_voucher_iff_paid",
            ),
            models.UniqueConstraint(
                fields=["provider", "provider_ref"],
                condition=~Q(provider_ref=""),
                name="payments_provider_ref_unique",
            ),
        ]

    def __str__(self) -> str:
        return self.reference


class PaymentEvent(UUIDModel):
    """Append-only record of every callback, status query and provider call (FR-077)."""

    class Kind(models.TextChoices):
        START = "start", "Payment request sent"
        CALLBACK = "callback", "Callback received"
        STATUS_QUERY = "status_query", "Status query"
        REFUND = "refund", "Refund request"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, null=True, related_name="+")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, related_name="events")
    provider = models.CharField(max_length=32)
    kind = models.CharField(max_length=14, choices=Kind.choices)
    event_id = models.CharField(max_length=120, blank=True)
    reference = models.CharField(max_length=40, blank=True)
    signature_ok = models.BooleanField(null=True)
    outcome = models.CharField(max_length=40, blank=True)
    payload = models.JSONField(default=dict)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "payment_events"
        ordering = ["created_at"]
        indexes = [
            models.Index(fields=["payment", "created_at"], name="payment_events_payment"),
            models.Index(fields=["created_at"], name="payment_events_time"),
        ]
        constraints = [
            # A provider's callback is processed once (SDD 8.4).
            models.UniqueConstraint(
                fields=["provider", "event_id"],
                condition=Q(kind="callback") & ~Q(event_id=""),
                name="payment_events_callback_once",
            )
        ]


class Refund(TenantScopedModel):
    """Money returned for a voucher that was never used (FR-159, BR-021)."""

    class Method(models.TextChoices):
        AGGREGATOR = "aggregator", "Through the aggregator"
        MANUAL = "manual", "Paid back by hand"

    class Status(models.TextChoices):
        REQUESTED = "requested", "Requested"
        COMPLETED = "completed", "Completed"
        FAILED = "failed", "Failed"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, related_name="refunds")
    amount_tzs = models.BigIntegerField()
    method = models.CharField(max_length=10, choices=Method.choices)
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.REQUESTED)
    reason = models.CharField(max_length=200)
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="+"
    )
    idempotency_key = models.CharField(max_length=80, blank=True)
    provider_ref = models.CharField(max_length=120, blank=True)
    last_error = models.CharField(max_length=255, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        db_table = "refunds"
        ordering = ["-created_at"]
        constraints = [
            models.CheckConstraint(condition=Q(amount_tzs__gt=0), name="refunds_amount_positive"),
            models.CheckConstraint(
                condition=Q(method__in=["aggregator", "manual"]), name="refunds_method_valid"
            ),
            models.CheckConstraint(
                condition=Q(status__in=["requested", "completed", "failed"]),
                name="refunds_status_valid",
            ),
            # At most one refund in progress or done per payment.
            models.UniqueConstraint(
                fields=["payment"],
                condition=Q(status__in=["requested", "completed"]),
                name="refunds_one_live_per_payment",
            ),
            models.UniqueConstraint(
                fields=["business", "idempotency_key"],
                condition=~Q(idempotency_key=""),
                name="refunds_idempotency_key_unique",
            ),
        ]


class ActivationJob(TenantScopedModel):
    """Logs the buyer in through the router API if the portal login did not (SDD 7.1)."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending"
        SUCCEEDED = "succeeded", "Succeeded"
        GAVE_UP = "gave_up", "Gave up"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    payment = models.OneToOneField(Payment, on_delete=models.PROTECT, related_name="activation")
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    attempts = models.PositiveSmallIntegerField(default=0)
    next_attempt_at = models.DateTimeField()
    give_up_at = models.DateTimeField()
    last_error = models.CharField(max_length=255, blank=True)

    class Meta:
        db_table = "activation_jobs"
        indexes = [
            models.Index(
                fields=["next_attempt_at"],
                condition=Q(status="pending"),
                name="activation_jobs_due",
            )
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(status__in=["pending", "succeeded", "gave_up"]),
                name="activation_jobs_status_valid",
            )
        ]


class ReconciliationRun(TenantScopedModel):
    """One business's comparison with the aggregator's report for one day (SDD 7.4)."""

    class Status(models.TextChoices):
        OPEN = "open", "Has flags to review"
        CLOSED = "closed", "Closed"
        ERROR = "error", "Report could not be fetched"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    day = models.DateField()
    provider = models.CharField(max_length=32)
    status = models.CharField(max_length=8, choices=Status.choices)
    matched = models.PositiveIntegerField(default=0)
    flagged = models.PositiveIntegerField(default=0)
    report_total_tzs = models.BigIntegerField(default=0)
    our_total_tzs = models.BigIntegerField(default=0)
    error = models.CharField(max_length=255, blank=True)
    closed_at = models.DateTimeField(null=True, blank=True)
    closed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )

    class Meta:
        db_table = "reconciliation_runs"
        ordering = ["-day"]
        constraints = [
            models.UniqueConstraint(fields=["business", "day"], name="reconciliation_runs_day"),
            models.CheckConstraint(
                condition=Q(status__in=["open", "closed", "error"]),
                name="reconciliation_runs_status_valid",
            ),
        ]


class ReconciliationItem(UUIDModel):
    """A difference between the aggregator's report and SmartHotspot (SDD 7.4)."""

    class Case(models.TextChoices):
        RECOVERED = "recovered", "Aggregator paid, SmartHotspot had not; voucher issued"
        MISSING_AT_PROVIDER = "missing_at_provider", "SmartHotspot paid, aggregator did not"
        AMOUNT_MISMATCH = "amount_mismatch", "Amounts differ"
        UNKNOWN_REFERENCE = "unknown_reference", "Reference not found in SmartHotspot"

    class Status(models.TextChoices):
        OPEN = "open", "Open"
        RESOLVED = "resolved", "Resolved"

    run = models.ForeignKey(ReconciliationRun, on_delete=models.PROTECT, related_name="items")
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    payment = models.ForeignKey(Payment, on_delete=models.PROTECT, null=True, related_name="+")
    reference = models.CharField(max_length=40)
    case = models.CharField(max_length=20, choices=Case.choices)
    report_amount_tzs = models.BigIntegerField(null=True)
    our_amount_tzs = models.BigIntegerField(null=True)
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.OPEN)
    resolution_note = models.CharField(max_length=300, blank=True)
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    resolved_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "reconciliation_items"
        ordering = ["created_at"]
        constraints = [
            models.UniqueConstraint(fields=["run", "reference"], name="reconciliation_items_once"),
            models.CheckConstraint(
                condition=Q(status="open") | Q(resolved_at__isnull=False),
                name="reconciliation_items_resolved_has_time",
            ),
        ]
