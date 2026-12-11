from celery import shared_task

from . import services


@shared_task(name="notifications.deliver_message")
def deliver_message(message_id: str) -> None:
    services.deliver(message_id)


@shared_task(name="notifications.deliver_due")
def deliver_due() -> int:
    return services.deliver_due()
