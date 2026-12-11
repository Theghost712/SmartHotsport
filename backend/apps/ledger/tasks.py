from celery import shared_task

from . import services


@shared_task(name="ledger.post_printed_sales")
def post_printed_sales() -> int:
    return services.post_printed_sales()
