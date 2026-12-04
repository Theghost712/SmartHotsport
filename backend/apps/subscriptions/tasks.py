from celery import shared_task

from . import services


@shared_task(name="subscriptions.check_all")
def check_all() -> dict:
    return services.check_all()
