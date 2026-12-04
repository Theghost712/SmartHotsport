from celery import shared_task

from . import services


@shared_task(name="retention.cleanup")
def cleanup() -> dict:
    return services.cleanup()
