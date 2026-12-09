"""Device drivers (SDD 8.6): one per router vendor, all with the same interface."""

from django.conf import settings

from .base import Capability, DeviceDriver, DriverError, HealthResult


def get_driver(device) -> DeviceDriver:
    if settings.DEVICE_DRIVER_MODE == "fake":
        from .fake import FakeDriver

        return FakeDriver()
    if device.vendor == "mikrotik":
        from .mikrotik import MikroTikDriver

        return MikroTikDriver()
    if device.vendor == "omada":
        from .omada import OmadaDriver

        return OmadaDriver()
    raise DriverError(f"No driver for vendor {device.vendor}")


__all__ = ["Capability", "DeviceDriver", "DriverError", "HealthResult", "get_driver"]
