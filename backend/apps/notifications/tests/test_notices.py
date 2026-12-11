"""In-app notices (FR-123)."""

import pytest

from apps.devices import services as devices
from apps.devices.drivers.fake import FakeDriver
from apps.notifications.services import notice
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db


def test_router_going_offline_posts_a_notice(api, hotspot, settings):
    FakeDriver.unreachable = {str(hotspot.device.id)}
    try:
        for _ in range(settings.DEVICE_OFFLINE_AFTER_MISSES):
            devices.check_device(hotspot.device)
    finally:
        FakeDriver.unreachable = set()
    login(api, hotspot.owner)
    body = api.get(f"/api/v1/businesses/{hotspot.business.id}/notices").json()
    assert body["unread"] == 1
    assert body["notices"][0]["code"] == "device_offline"
    assert body["notices"][0]["link"] == "devices"


def test_mark_all_read(api, hotspot):
    notice(hotspot.business, code="x", text="Hello")
    login(api, hotspot.owner)
    url = f"/api/v1/businesses/{hotspot.business.id}/notices"
    assert api.post(f"{url}/read").json() == {"marked": 1}
    assert api.get(url).json()["unread"] == 0


def test_cashier_sees_no_notices(api, hotspot, make_user, add_member):
    cashier = make_user()
    add_member(hotspot.business, cashier, BusinessMember.Role.CASHIER)
    login(api, cashier)
    assert api.get(f"/api/v1/businesses/{hotspot.business.id}/notices").status_code == 403
