"""Refunds for vouchers that were never used (SDD 7.5, FR-159, BR-021).

The voucher is suspended while the refund is in flight, so it cannot be used and
refunded at the same time; a failed refund puts it back as it was.
"""

import logging

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.ledger import services as ledger
from apps.notifications.services import queue_message
from apps.vouchers.models import Voucher
from apps.vouchers.services import change_status

from .models import Payment, PaymentEvent, Refund
from .providers import get_provider
from .services import _event, get_merchant, get_payment

logger = logging.getLogger(__name__)

REFUNDABLE_VOUCHER = {Voucher.Status.SOLD, Voucher.Status.SUSPENDED}


def _never_used(voucher: Voucher) -> bool:
    return (
        voucher.first_login_at is None
        and voucher.used_seconds == 0
        and voucher.used_bytes == 0
        and voucher.status in REFUNDABLE_VOUCHER
    )


def request_refund(
    *,
    actor,
    business,
    payment_id,
    method: str,
    reason: str,
    idempotency_key: str = "",
    request=None,
) -> Refund:
    payment = get_payment(business, payment_id)
    if idempotency_key:
        existing = (
            Refund.objects.for_business(business).filter(idempotency_key=idempotency_key).first()
        )
        if existing is not None:
            if existing.payment_id != payment.pk:
                raise ServiceError(
                    "idempotency_key_reused",
                    "This Idempotency-Key was already used for another payment.",
                    status_code=409,
                )
            return existing
    with transaction.atomic():
        payment = Payment.all_objects.select_for_update().get(pk=payment.pk)
        if payment.status != Payment.Status.SUCCESSFUL:
            raise ServiceError(
                "not_refundable", "Only a successful payment can be refunded.", status_code=409
            )
        voucher = Voucher.all_objects.select_for_update().get(pk=payment.voucher_id)
        if not _never_used(voucher):
            raise ServiceError(
                "voucher_used",
                "This voucher has been used, so the payment cannot be refunded.",
                status_code=409,
            )
        if payment.refunds.filter(status__in=["requested", "completed"]).exists():
            raise ServiceError(
                "refund_exists", "A refund for this payment already exists.", status_code=409
            )
        refund = Refund.objects.create(
            business_id=payment.business_id,
            payment=payment,
            amount_tzs=payment.amount_tzs,
            method=method,
            reason=reason[:200],
            requested_by=actor,
            idempotency_key=idempotency_key[:80],
        )
        if voucher.status != Voucher.Status.SUSPENDED:
            change_status(voucher, Voucher.Status.SUSPENDED, reason="refund_requested", actor=actor)
        audit.record(
            "refund.requested",
            actor=actor,
            business=business,
            obj=refund,
            request=request,
            details={
                "payment": payment.reference,
                "method": method,
                "amount_tzs": refund.amount_tzs,
            },
        )
    if method == Refund.Method.MANUAL:
        return complete_refund(refund.pk, actor=actor, request=request)
    result = get_provider(payment.provider).refund(
        merchant=get_merchant(payment.business_id),
        payment=payment,
        amount_tzs=refund.amount_tzs,
        idempotency_key=f"refund:{refund.pk}",
    )
    _event(
        payment,
        PaymentEvent.Kind.REFUND,
        outcome="accepted" if result.ok else "refused",
        payload={"refund": str(refund.pk), "error": result.error},
    )
    if result.ok:
        return complete_refund(
            refund.pk, actor=actor, provider_ref=result.provider_ref, request=request
        )
    _fail_refund(refund.pk, error=result.error, actor=actor)
    raise ServiceError(
        "refund_failed",
        "The aggregator did not accept the refund. The voucher is usable again.",
        status_code=502,
        details={"provider_message": result.error[:200]},
    )


def _fail_refund(refund_id, *, error: str, actor) -> None:
    with transaction.atomic():
        refund = Refund.all_objects.select_for_update().get(pk=refund_id)
        refund.status = Refund.Status.FAILED
        refund.last_error = error[:255]
        refund.save(update_fields=["status", "last_error", "updated_at"])
        voucher = Voucher.all_objects.select_for_update().get(pk=refund.payment.voucher_id)
        if voucher.status == Voucher.Status.SUSPENDED:
            change_status(
                voucher,
                voucher.status_before_suspension or Voucher.Status.SOLD,
                reason="refund_failed",
                actor=actor,
            )


def complete_refund(refund_id, *, actor, provider_ref: str = "", request=None) -> Refund:
    """Refund Completed, voucher Refunded, ledger reversed and SMS queued, together."""
    with transaction.atomic():
        refund = Refund.all_objects.select_for_update().get(pk=refund_id)
        if refund.status == Refund.Status.COMPLETED:
            return refund
        payment = (
            Payment.all_objects.select_for_update()
            .select_related("business")
            .get(pk=refund.payment_id)
        )
        voucher = Voucher.all_objects.select_for_update().get(pk=payment.voucher_id)
        refund.status = Refund.Status.COMPLETED
        refund.completed_at = timezone.now()
        refund.provider_ref = provider_ref[:120]
        refund.save(update_fields=["status", "completed_at", "provider_ref", "updated_at"])
        change_status(voucher, Voucher.Status.REFUNDED, reason="refunded", actor=actor)
        payment.status = Payment.Status.REFUNDED
        payment.save(update_fields=["status", "updated_at"])
        ledger.post_refund(refund=refund, actor=actor)
        queue_message(
            channel="sms",
            recipient=payment.msisdn,
            body=(
                f"{payment.business.name}: TZS {refund.amount_tzs:,} za malipo {payment.reference} "
                f"zimerudishwa. Your payment {payment.reference} of TZS {refund.amount_tzs:,} "
                "has been refunded."
            ),
            idempotency_key=f"sms:refund:{refund.pk}",
            business=payment.business,
        )
        audit.record(
            "refund.completed",
            actor=actor,
            business=payment.business,
            obj=refund,
            request=request,
            details={"payment": payment.reference, "method": refund.method},
        )
    logger.info("refund completed", extra={"reference": payment.reference})
    return refund
