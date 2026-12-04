"""Double-entry ledger (SDD 5.2, D-08, FR-109, FR-164).

Debits are positive and credits negative; every transaction's entries sum to zero,
which a deferred database trigger checks at commit. Transactions and entries are
append-only: a mistake is fixed by a new reversing transaction.
"""

from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import UUIDModel
from apps.tenancy.models import Business, TenantScopedModel


class LedgerAccount(TenantScopedModel):
    class Code(models.TextChoices):
        AGGREGATOR_CLEARING = "aggregator_clearing", "Mobile money (aggregator)"
        CASH_ON_HAND = "cash_on_hand", "Cash on hand"
        SALES_REVENUE = "sales_revenue", "Sales revenue"
        REFUNDS = "refunds", "Refunds"
        AGENT_COMMISSION = "agent_commission", "Agent commission"
        ADJUSTMENTS = "adjustments", "Adjustments"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    code = models.CharField(max_length=32, choices=Code.choices)
    name = models.CharField(max_length=80)

    class Meta:
        db_table = "ledger_accounts"
        constraints = [
            models.UniqueConstraint(fields=["business", "code"], name="ledger_accounts_code_unique")
        ]


class LedgerTransaction(UUIDModel):
    class Kind(models.TextChoices):
        SALE = "sale", "Sale"
        REFUND = "refund", "Refund"
        COMMISSION = "commission", "Commission"
        ADJUSTMENT = "adjustment", "Adjustment"
        SUBSCRIPTION = "subscription", "Subscription"
        REVERSAL = "reversal", "Reversal"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    kind = models.CharField(max_length=12, choices=Kind.choices)
    idempotency_key = models.CharField(max_length=120, unique=True)
    occurred_at = models.DateTimeField()
    memo = models.CharField(max_length=200, blank=True)
    channel = models.CharField(max_length=8, blank=True)
    payment_method = models.CharField(max_length=20, blank=True)
    location_id = models.UUIDField(null=True, blank=True)
    voucher_id = models.UUIDField(null=True, blank=True)
    payment_id = models.UUIDField(null=True, blank=True)
    reverses = models.OneToOneField(
        "self", on_delete=models.PROTECT, null=True, blank=True, related_name="reversed_by"
    )
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, null=True, related_name="+"
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "ledger_transactions"
        indexes = [
            models.Index(fields=["business", "occurred_at"], name="ledger_tx_business_time"),
            models.Index(fields=["voucher_id"], name="ledger_tx_voucher"),
        ]
        constraints = [
            models.CheckConstraint(
                condition=Q(
                    kind__in=[
                        "sale",
                        "refund",
                        "commission",
                        "adjustment",
                        "subscription",
                        "reversal",
                    ]
                ),
                name="ledger_tx_kind_valid",
            )
        ]


class LedgerEntry(UUIDModel):
    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="+")
    transaction = models.ForeignKey(
        LedgerTransaction, on_delete=models.PROTECT, related_name="entries"
    )
    account = models.ForeignKey(LedgerAccount, on_delete=models.PROTECT, related_name="entries")
    amount_tzs = models.BigIntegerField()
    currency = models.CharField(max_length=3, default="TZS")

    class Meta:
        db_table = "ledger_entries"
        indexes = [models.Index(fields=["account"], name="ledger_entries_account")]
        constraints = [
            models.CheckConstraint(condition=~Q(amount_tzs=0), name="ledger_entries_not_zero"),
            models.CheckConstraint(condition=Q(currency="TZS"), name="ledger_entries_tzs"),
        ]
