"""Subscription state, grace period and notices (FR-126, FR-129, SDD 11.1)."""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.notifications.services import notice, queue_message
from apps.tenancy.models import Business, BusinessMember

from .models import Plan, Subscription

logger = logging.getLogger(__name__)
GRACE = timedelta(days=7)


def get_subscription(business) -> Subscription | None:
    return Subscription.objects.for_business(business).select_related("plan").first()


def allows_online_sales(business) -> bool:
    """New online sales stop when the grace period ends; sessions are never cut (FR-129)."""
    subscription = get_subscription(business)
    if subscription is None:
        # Pilot businesses without a plan keep selling unless the platform says otherwise.
        return not settings.SUBSCRIPTION_REQUIRED
    return subscription.state() != Subscription.State.EXPIRED


@transaction.atomic
def set_subscription(*, actor, business_id, plan_id, period_end, note="", request=None):
    """The Super Administrator records a plan and the date it is paid up to (FR-125)."""
    business = Business.objects.filter(pk=business_id).first()
    plan = Plan.objects.filter(pk=plan_id, is_active=True).first()
    if business is None or plan is None:
        raise ServiceError("not_found", "Business or plan not found.", status_code=404)
    subscription = Subscription.objects.for_business(
        business
    ).select_for_update().first() or Subscription(business=business)
    subscription.plan = plan
    subscription.period_end = period_end
    subscription.grace_end = period_end + GRACE
    if subscription.state() == Subscription.State.ACTIVE:
        subscription.grace_notified_at = None
        subscription.expiry_notified_at = None
    subscription.note = note[:200]
    subscription.save()
    audit.record(
        "subscription.set",
        actor=actor,
        business=business,
        obj=subscription,
        request=request,
        details={"plan": plan.name, "period_end": period_end.isoformat()},
    )
    return subscription


def _owners(business_id) -> list[str]:
    return list(
        BusinessMember.objects.for_business(business_id)
        .filter(role=BusinessMember.Role.OWNER, user__is_active=True)
        .values_list("user__phone", flat=True)
    )


def _notify(subscription: Subscription, kind: str) -> None:
    name = subscription.business.name
    end = timezone.localtime(subscription.grace_end).strftime("%d/%m/%Y")
    texts = {
        "grace": (
            f"SmartHotspot: Usajili wa {name} umeisha. Mauzo ya mtandaoni yataendelea hadi "
            f"{end}. Your subscription has ended; online sales continue until {end}."
        ),
        "expired": (
            f"SmartHotspot: Mauzo ya mtandaoni ya {name} yamesimamishwa. Vocha zilizopo "
            "zinaendelea kufanya kazi. Online sales have stopped; existing vouchers still work."
        ),
    }
    notice(
        subscription.business,
        code=f"subscription_{kind}",
        text="Subscription ended: online sales continue until " + end
        if kind == "grace"
        else "Online sales stopped: the subscription grace period ended",
        level="warning" if kind == "grace" else "danger",
        link="subscription",
    )
    for phone in _owners(subscription.business_id):
        queue_message(
            channel="sms",
            recipient=phone,
            body=texts[kind],
            idempotency_key=f"subscription:{kind}:{subscription.pk}:{subscription.period_end:%Y%m%d}:{phone}",
            business=subscription.business,
        )


def check_all() -> dict:
    """Hourly: tell owners when the grace period starts and when online sales stop."""
    now = timezone.now()
    counts = {"grace": 0, "expired": 0}
    starting_grace = Subscription.all_objects.filter(
        period_end__lte=now, grace_end__gt=now, grace_notified_at__isnull=True
    ).select_related("business")
    for subscription in starting_grace:
        _notify(subscription, "grace")
        Subscription.all_objects.filter(pk=subscription.pk).update(grace_notified_at=now)
        counts["grace"] += 1
    expiring = Subscription.all_objects.filter(
        grace_end__lte=now, expiry_notified_at__isnull=True
    ).select_related("business")
    for subscription in expiring:
        _notify(subscription, "expired")
        Subscription.all_objects.filter(pk=subscription.pk).update(expiry_notified_at=now)
        audit.record("subscription.expired", business=subscription.business, obj=subscription)
        counts["expired"] += 1
    if any(counts.values()):
        logger.info("subscription check", extra=counts)
    return counts
