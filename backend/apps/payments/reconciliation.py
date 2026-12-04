"""Daily reconciliation with the aggregator's report (SDD 7.4, FR-078, FR-166).

Matched payments are only counted. Every difference becomes an item a super admin
resolves; when none are open the day is closed. Re-running a day that was fetched
successfully changes nothing.
"""

import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import transaction
from django.db.models import Sum
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError

from .models import (
    FINAL_WITH_VOUCHER,
    MerchantAccount,
    Payment,
    ReconciliationItem,
    ReconciliationRun,
)
from .providers import ProviderError, ProviderStatus, get_provider
from .services import apply_success

logger = logging.getLogger(__name__)
Case = ReconciliationItem.Case


def day_bounds(day: date) -> tuple[datetime, datetime]:
    """Start and end of a day in East Africa Time (SDD 7.4)."""
    start = datetime.combine(day, time.min, tzinfo=ZoneInfo(settings.TIME_ZONE))
    return start, start + timedelta(days=1)


def reconcile_business(merchant: MerchantAccount, day: date) -> ReconciliationRun:
    existing = ReconciliationRun.objects.for_business(merchant.business_id).filter(day=day).first()
    if existing is not None and existing.status != ReconciliationRun.Status.ERROR:
        return existing
    provider = get_provider(merchant.provider)
    try:
        lines = provider.fetch_report(merchant=merchant, day=day)
    except ProviderError as exc:
        run, _ = ReconciliationRun.all_objects.update_or_create(
            business_id=merchant.business_id,
            day=day,
            defaults={
                "provider": merchant.provider,
                "status": ReconciliationRun.Status.ERROR,
                "error": str(exc)[:255],
            },
        )
        logger.error("reconciliation report unavailable", extra={"day": day.isoformat()})
        return run

    start, end = day_bounds(day)
    ours = {
        p.reference: p
        for p in Payment.objects.for_business(merchant.business_id).filter(
            provider=merchant.provider, created_at__gte=start, created_at__lt=end
        )
    }
    flags: list[dict] = []
    matched = 0
    seen: set[str] = set()
    for line in lines:
        seen.add(line.reference)
        payment = ours.get(line.reference) or (
            Payment.objects.for_business(merchant.business_id)
            .filter(reference=line.reference)
            .first()
        )
        paid_here = payment is not None and payment.status in FINAL_WITH_VOUCHER
        flag = {
            "reference": line.reference,
            "payment": payment,
            "report_amount_tzs": line.amount_tzs,
            "our_amount_tzs": payment.amount_tzs if payment else None,
        }
        if line.status != ProviderStatus.SUCCESSFUL:
            if paid_here:
                flags.append({**flag, "case": Case.MISSING_AT_PROVIDER})
            continue
        if payment is None:
            flags.append({**flag, "case": Case.UNKNOWN_REFERENCE})
        elif line.amount_tzs != payment.amount_tzs:
            flags.append({**flag, "case": Case.AMOUNT_MISMATCH})
        elif paid_here:
            matched += 1
        else:
            # The aggregator took the money but SmartHotspot never heard: issue the voucher.
            apply_success(
                payment.pk,
                source="reconciliation",
                amount_tzs=line.amount_tzs,
                provider_ref=line.provider_ref,
            )
            flags.append({**flag, "case": Case.RECOVERED})
    for reference, payment in ours.items():
        if reference not in seen and payment.status in FINAL_WITH_VOUCHER:
            flags.append(
                {
                    "reference": reference,
                    "payment": payment,
                    "report_amount_tzs": None,
                    "our_amount_tzs": payment.amount_tzs,
                    "case": Case.MISSING_AT_PROVIDER,
                }
            )

    report_total = sum(
        line.amount_tzs for line in lines if line.status == ProviderStatus.SUCCESSFUL
    )
    our_total = (
        Payment.objects.for_business(merchant.business_id)
        .filter(
            provider=merchant.provider,
            created_at__gte=start,
            created_at__lt=end,
            status__in=FINAL_WITH_VOUCHER,
        )
        .aggregate(total=Sum("amount_tzs"))["total"]
        or 0
    )
    now = timezone.now()
    with transaction.atomic():
        run, _ = ReconciliationRun.all_objects.update_or_create(
            business_id=merchant.business_id,
            day=day,
            defaults={
                "provider": merchant.provider,
                "status": ReconciliationRun.Status.OPEN
                if flags
                else ReconciliationRun.Status.CLOSED,
                "matched": matched,
                "flagged": len(flags),
                "report_total_tzs": report_total,
                "our_total_tzs": our_total,
                "error": "",
                "closed_at": None if flags else now,
            },
        )
        for flag in flags:
            payment = flag.pop("payment")
            ReconciliationItem.objects.get_or_create(
                run=run,
                reference=flag["reference"],
                defaults={**flag, "business_id": merchant.business_id, "payment": payment},
            )
            if payment is not None and flag["case"] != Case.RECOVERED:
                Payment.all_objects.filter(pk=payment.pk).update(
                    needs_review=True, review_note=Case(flag["case"]).label[:200]
                )
    logger.info(
        "reconciliation done",
        extra={"day": day.isoformat(), "matched": matched, "flagged": len(flags)},
    )
    return run


def reconcile_day(day: date) -> list[ReconciliationRun]:
    merchants = MerchantAccount.all_objects.filter(status=MerchantAccount.Status.VERIFIED)
    return [reconcile_business(merchant, day) for merchant in merchants]


def reconcile_previous_day() -> int:
    yesterday = timezone.localdate() - timedelta(days=1)
    return len(reconcile_day(yesterday))


def resolve_item(*, actor, item_id, note: str, request=None) -> ReconciliationItem:
    """A super admin records a decision; the day closes when nothing is open (FR-166)."""
    with transaction.atomic():
        item = (
            ReconciliationItem.objects.select_for_update()
            .select_related("run", "business")
            .filter(pk=item_id)
            .first()
        )
        if item is None:
            raise ServiceError("not_found", "Reconciliation item not found.", status_code=404)
        if item.status == ReconciliationItem.Status.RESOLVED:
            return item
        item.status = ReconciliationItem.Status.RESOLVED
        item.resolution_note = note[:300]
        item.resolved_by = actor
        item.resolved_at = timezone.now()
        item.save()
        if item.payment_id:
            Payment.all_objects.filter(pk=item.payment_id).update(needs_review=False)
        run = ReconciliationRun.all_objects.select_for_update().get(pk=item.run_id)
        if not run.items.filter(status=ReconciliationItem.Status.OPEN).exists():
            run.status = ReconciliationRun.Status.CLOSED
            run.closed_at = timezone.now()
            run.closed_by = actor
            run.save(update_fields=["status", "closed_at", "closed_by", "updated_at"])
        audit.record(
            "reconciliation.resolved",
            actor=actor,
            business=item.business,
            obj=item,
            request=request,
            details={"reference": item.reference, "case": item.case, "note": note[:300]},
        )
    return item
