"""Apply the retention periods in SRS 4.7 automatically (NFR-050).

Runs daily at 03:00 East Africa Time. Each step deletes in bounded batches and can run
again safely. Ledger and payment records are never removed here: their legal period is
still to be confirmed (SRS 17), so they are kept.
"""

import logging
from datetime import timedelta

from django.db import connection, transaction
from django.db.models import Q
from django.utils import timezone

from apps.accounts.models import OneTimeCode
from apps.customers import services as customers
from apps.customers.models import Customer
from apps.devices.models import DeviceHealth
from apps.notifications.models import OutboxMessage

logger = logging.getLogger(__name__)

DEVICE_LOG_DAYS = 183  # 6 months
AUDIT_LOG_DAYS = 730  # 24 months
SESSION_DETAIL_MONTHS = 12
CUSTOMER_INACTIVE_DAYS = 730  # while active plus 24 months
OTP_DAYS = 30
OUTBOX_DAYS = 90
BATCH = 5000


def _delete_batches(queryset) -> int:
    total = 0
    while True:
        ids = list(queryset.values_list("pk", flat=True)[:BATCH])
        if not ids:
            return total
        deleted, _ = queryset.model._base_manager.filter(pk__in=ids).delete()
        total += deleted


def purge_audit_logs(before) -> int:
    """Audit rows are append-only; the trigger allows this one retention path (migration 0002)."""
    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute("SELECT set_config('smarthotspot.retention', 'on', true)")
        cursor.execute("DELETE FROM audit_logs WHERE created_at < %s", [before])
        return cursor.rowcount


def retire_session_partitions() -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT radacct_retire_partitions(%s)", [SESSION_DETAIL_MONTHS])
        return [row[0] for row in cursor.fetchall()]


def anonymise_inactive_customers(now) -> int:
    cutoff = now - timedelta(days=CUSTOMER_INACTIVE_DAYS)
    stale = Customer.all_objects.filter(
        Q(last_purchase_at__lt=cutoff) | Q(last_purchase_at__isnull=True, created_at__lt=cutoff),
        data_deleted_at__isnull=True,
    )[:BATCH]
    from apps.payments.selectors import forget_customer_numbers

    count = 0
    for customer in stale:
        customers.delete_personal_data(actor=None, customer=customer)
        forget_customer_numbers(customer)
        count += 1
    return count


def cleanup() -> dict:
    now = timezone.now()
    result = {
        "device_health": _delete_batches(
            DeviceHealth.objects.filter(checked_at__lt=now - timedelta(days=DEVICE_LOG_DAYS))
        ),
        "otp_codes": _delete_batches(
            OneTimeCode.objects.filter(expires_at__lt=now - timedelta(days=OTP_DAYS))
        ),
        "outbox_messages": _delete_batches(
            OutboxMessage.objects.filter(
                status__in=["sent", "failed"], created_at__lt=now - timedelta(days=OUTBOX_DAYS)
            )
        ),
        "audit_logs": purge_audit_logs(now - timedelta(days=AUDIT_LOG_DAYS)),
        "customers_anonymised": anonymise_inactive_customers(now),
        "session_partitions_retired": len(retire_session_partitions()),
    }
    logger.info("retention cleanup", extra=result)
    return result
