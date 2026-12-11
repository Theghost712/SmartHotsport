from celery import shared_task

from . import services


@shared_task(name="vouchers.expire_vouchers")
def expire_vouchers() -> int:
    return services.expire_vouchers()
