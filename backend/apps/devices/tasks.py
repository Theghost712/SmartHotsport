import logging

from celery import shared_task

from . import services

logger = logging.getLogger(__name__)


@shared_task(name="devices.check_device")
def check_device(device_id: str) -> None:
    device = services.NetworkDevice.all_objects.filter(pk=device_id).first()
    if device is not None:
        services.check_device(device)


@shared_task(name="devices.check_all_devices")
def check_all_devices() -> int:
    ids = list(services.devices_to_check().values_list("id", flat=True))
    for device_id in ids:
        check_device.delay(str(device_id))
    return len(ids)
