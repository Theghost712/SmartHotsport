"""Post and reverse ledger transactions; balances (SDD 5.2, BR-009, BR-015)."""

from django.db import IntegrityError, transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit

from .models import LedgerAccount, LedgerEntry, LedgerTransaction

Code = LedgerAccount.Code
Kind = LedgerTransaction.Kind


class LedgerError(Exception):
    pass


def account(business_id, code: str) -> LedgerAccount:
    acct, _ = LedgerAccount.all_objects.get_or_create(
        business_id=business_id, code=code, defaults={"name": Code(code).label}
    )
    return acct


def post(
    *,
    business_id,
    kind: str,
    idempotency_key: str,
    lines: list[tuple[str, int]],
    memo: str = "",
    actor=None,
    reverses=None,
    **refs,
) -> LedgerTransaction:
    """Post one balanced transaction once. Repeating the same key returns the first one."""
    if sum(amount for _, amount in lines) != 0 or not lines:
        raise LedgerError("Entries must balance to zero")
    existing = LedgerTransaction.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing
    try:
        with transaction.atomic():
            tx = LedgerTransaction.objects.create(
                business_id=business_id,
                kind=kind,
                idempotency_key=idempotency_key,
                occurred_at=timezone.now(),
                memo=memo[:200],
                actor=actor,
                reverses=reverses,
                **refs,
            )
            LedgerEntry.objects.bulk_create(
                [
                    LedgerEntry(
                        business_id=business_id,
                        transaction=tx,
                        account=account(business_id, code),
                        amount_tzs=amount,
                    )
                    for code, amount in lines
                    if amount
                ]
            )
    except IntegrityError:
        existing = LedgerTransaction.objects.filter(idempotency_key=idempotency_key).first()
        if existing is None:
            raise
        return existing
    return tx


SALE_ACCOUNTS = {
    "online": Code.AGGREGATOR_CLEARING,
    "agent": Code.AGGREGATOR_CLEARING,
    "printed": Code.CASH_ON_HAND,
    "manual": Code.CASH_ON_HAND,
}


def post_sale(
    *, voucher, amount_tzs: int, channel: str, payment=None, location_id=None, actor=None
) -> LedgerTransaction:
    key = f"sale:payment:{payment.pk}" if payment else f"sale:voucher:{voucher.pk}"
    return post(
        business_id=voucher.business_id,
        kind=Kind.SALE,
        idempotency_key=key,
        lines=[(SALE_ACCOUNTS[channel], amount_tzs), (Code.SALES_REVENUE, -amount_tzs)],
        memo=f"Voucher {voucher.terms.get('package_name', '')}",
        channel=channel,
        payment_method=(payment.provider if payment else "cash"),
        location_id=location_id or (payment.location_id if payment else None),
        voucher_id=voucher.pk,
        payment_id=payment.pk if payment else None,
        actor=actor,
    )


def post_refund(*, refund, actor=None) -> LedgerTransaction:
    payment = refund.payment
    paid_into = Code.AGGREGATOR_CLEARING if refund.method == "aggregator" else Code.CASH_ON_HAND
    return post(
        business_id=refund.business_id,
        kind=Kind.REFUND,
        idempotency_key=f"refund:{refund.pk}",
        lines=[(Code.REFUNDS, refund.amount_tzs), (paid_into, -refund.amount_tzs)],
        memo=refund.reason,
        channel="online",
        payment_method=payment.provider,
        location_id=payment.location_id,
        voucher_id=payment.voucher_id,
        payment_id=payment.pk,
        actor=actor,
    )


@transaction.atomic
def reverse(*, original: LedgerTransaction, reason: str, actor, request=None) -> LedgerTransaction:
    """Undo a transaction with an opposite one, dated today (FR-164, FR-166)."""
    lines = [(entry.account.code, -entry.amount_tzs) for entry in original.entries.all()]
    tx = post(
        business_id=original.business_id,
        kind=Kind.REVERSAL,
        idempotency_key=f"reversal:{original.pk}",
        lines=lines,
        memo=reason,
        actor=actor,
        reverses=original,
        channel=original.channel,
        payment_method=original.payment_method,
        location_id=original.location_id,
        voucher_id=original.voucher_id,
        payment_id=original.payment_id,
    )
    audit.record(
        "ledger.reversed",
        actor=actor,
        business=original.business,
        request=request,
        details={"transaction_id": str(original.pk), "reason": reason},
    )
    return tx


def balances(business_id) -> dict[str, int]:
    rows = (
        LedgerEntry.objects.filter(business_id=business_id)
        .values("account__code")
        .annotate(total=Sum("amount_tzs"))
    )
    return {row["account__code"]: row["total"] for row in rows}


PRINTED_SALES_SQL = """
SELECT v.id FROM vouchers v
WHERE v.channel = 'printed' AND v.sold_at IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM ledger_transactions t
      WHERE t.idempotency_key = 'sale:voucher:' || v.id::text
  )
LIMIT 2000
"""


def post_printed_sales() -> int:
    """Record the sale of printed vouchers at their first login (SRS 3.6, BR-009)."""
    from django.db import connection

    from apps.radius.models import Radacct
    from apps.vouchers.models import Voucher

    with connection.cursor() as cursor:
        cursor.execute(PRINTED_SALES_SQL)
        ids = [row[0] for row in cursor.fetchall()]
    for voucher in Voucher.all_objects.filter(pk__in=ids):
        first = (
            Radacct.objects.filter(voucher_id=voucher.pk)
            .order_by("acctstarttime")
            .values_list("device_id", flat=True)
            .first()
        )
        location_id = None
        if first:
            from apps.devices.models import NetworkDevice

            location_id = (
                NetworkDevice.all_objects.filter(pk=first)
                .values_list("location_id", flat=True)
                .first()
            )
        post_sale(
            voucher=voucher,
            amount_tzs=voucher.terms["price_tzs"],
            channel="printed",
            location_id=location_id,
        )
    return len(ids)
