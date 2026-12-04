"""Celery application: background jobs and the schedule in SDD 11.1."""

import os

from celery import Celery
from celery.schedules import crontab

os.environ.setdefault("DJANGO_SETTINGS_MODULE", "config.settings")

app = Celery("smarthotspot")
app.config_from_object("django.conf:settings", namespace="CELERY")
app.autodiscover_tasks()

MINUTE = 60.0

# Every job is safe to run twice: each locks the rows it works on (SDD 11.2).
app.conf.beat_schedule = {
    "outbox-deliver-due": {"task": "notifications.deliver_due", "schedule": 30.0},
    "device-health": {"task": "devices.check_all_devices", "schedule": MINUTE},
    "usage-rollup": {"task": "radius.usage_rollup", "schedule": MINUTE},
    "stale-sessions": {"task": "radius.close_stale_sessions", "schedule": 5 * MINUTE},
    "voucher-expiry": {"task": "vouchers.expire_vouchers", "schedule": 5 * MINUTE},
    "payment-expiry": {"task": "payments.expire_pending", "schedule": MINUTE},
    "activation-jobs": {"task": "payments.run_activation_jobs", "schedule": 15.0},
    "printed-sales": {"task": "ledger.post_printed_sales", "schedule": MINUTE},
    "reconciliation": {
        "task": "payments.reconcile_previous_day",
        "schedule": crontab(hour=2, minute=0),
    },
    "subscription-check": {"task": "subscriptions.check_all", "schedule": crontab(minute=7)},
    "retention-cleanup": {"task": "core.retention_cleanup", "schedule": crontab(hour=3, minute=0)},
    "radacct-partitions": {
        "task": "radius.ensure_partitions",
        "schedule": crontab(day_of_month=20, hour=1, minute=0),
    },
}
