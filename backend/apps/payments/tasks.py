from celery import shared_task

from . import reconciliation, services


@shared_task(name="payments.expire_pending")
def expire_pending() -> int:
    return services.expire_pending()


@shared_task(name="payments.run_activation_jobs")
def run_activation_jobs() -> dict:
    return services.run_activation_jobs()


@shared_task(name="payments.reconcile_previous_day")
def reconcile_previous_day() -> int:
    return reconciliation.reconcile_previous_day()
