"""Prometheus metrics for the alerts in SDD 11.3, read from the database and Redis.

Each value is cheap to compute (indexed counts) so Prometheus can scrape every 30 s.
"""

from datetime import timedelta

from django.conf import settings
from django.db import connection
from django.db.models import Count, Min
from django.utils import timezone


def _gauge(lines: list[str], name: str, help_text: str, samples) -> None:
    lines.append(f"# HELP {name} {help_text}")
    lines.append(f"# TYPE {name} gauge")
    if isinstance(samples, dict):
        for labels, value in samples.items():
            label_text = ",".join(f'{k}="{v}"' for k, v in labels)
            lines.append(f"{name}{{{label_text}}} {value}")
    else:
        lines.append(f"{name} {samples}")


def _age(oldest, now) -> float:
    return round((now - oldest).total_seconds(), 1) if oldest else 0


def _celery_queue_length() -> int:
    try:
        import redis

        client = redis.Redis.from_url(settings.CELERY_BROKER_URL, socket_timeout=1)
        return int(client.llen("celery"))
    except Exception:  # noqa: BLE001 - a missing broker shows as -1, which alerts
        return -1


def _replica_lag_seconds() -> float:
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT COALESCE(MAX(EXTRACT(EPOCH FROM replay_lag)), 0) FROM pg_stat_replication"
        )
        return float(cursor.fetchone()[0] or 0)


def render() -> str:
    from apps.devices.models import NetworkDevice
    from apps.notifications.models import OutboxMessage
    from apps.payments.models import Payment, PaymentEvent, ReconciliationItem
    from apps.radius.models import Radacct, RadPostAuth

    now = timezone.now()
    lines: list[str] = []
    oldest_pending = Payment.all_objects.filter(status__in=["initiated", "pending"]).aggregate(
        oldest=Min("created_at")
    )["oldest"]
    _gauge(
        lines,
        "smarthotspot_payment_pending_oldest_seconds",
        "Age of the oldest payment still waiting",
        _age(oldest_pending, now),
    )
    _gauge(
        lines,
        "smarthotspot_payment_callbacks_rejected_10m",
        "Callbacks refused (signature) in the last 10 minutes",
        PaymentEvent.objects.filter(
            kind="callback", signature_ok=False, created_at__gte=now - timedelta(minutes=10)
        ).count(),
    )
    _gauge(
        lines,
        "smarthotspot_payments_needing_review",
        "Payments flagged for review",
        Payment.all_objects.filter(needs_review=True).count(),
    )
    backlog = OutboxMessage.objects.filter(status="pending").aggregate(
        n=Count("id"), oldest=Min("created_at")
    )
    _gauge(lines, "smarthotspot_outbox_backlog", "Messages waiting to be sent", backlog["n"])
    _gauge(
        lines,
        "smarthotspot_outbox_oldest_seconds",
        "Age of the oldest waiting message",
        _age(backlog["oldest"], now),
    )
    devices = dict(
        NetworkDevice.all_objects.values("status")
        .annotate(n=Count("id"))
        .values_list("status", "n")
    )
    _gauge(
        lines,
        "smarthotspot_devices",
        "Routers by status",
        {
            (("status", status),): devices.get(status, 0)
            for status in ("online", "offline", "pending")
        },
    )
    hour = now - timedelta(hours=1)
    replies = dict(
        RadPostAuth.objects.filter(authdate__gte=hour)
        .values("reply")
        .annotate(n=Count("id"))
        .values_list("reply", "n")
    )
    _gauge(
        lines,
        "smarthotspot_radius_auth_1h",
        "RADIUS answers in the last hour",
        {
            (("reply", reply),): replies.get(reply, 0)
            for reply in ("Access-Accept", "Access-Reject")
        },
    )
    _gauge(
        lines,
        "smarthotspot_sessions_active",
        "Open accounting sessions",
        Radacct.objects.filter(acctstoptime__isnull=True).count(),
    )
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM radacct_default")
        _gauge(
            lines,
            "smarthotspot_radacct_default_rows",
            "Accounting rows outside every monthly partition",
            cursor.fetchone()[0],
        )
    _gauge(
        lines,
        "smarthotspot_reconciliation_open_items",
        "Reconciliation differences not yet resolved",
        ReconciliationItem.objects.filter(status="open").count(),
    )
    _gauge(
        lines,
        "smarthotspot_celery_queue_length",
        "Tasks waiting in the Celery queue",
        _celery_queue_length(),
    )
    _gauge(
        lines,
        "smarthotspot_replica_lag_seconds",
        "Streaming replica replay lag",
        _replica_lag_seconds(),
    )
    return "\n".join(lines) + "\n"
