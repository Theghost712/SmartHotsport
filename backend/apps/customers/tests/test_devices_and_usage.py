"""Blocking a phone by MAC address (FR-099) and usage per customer (FR-098)."""

import pytest
from django.db import connection
from django.utils import timezone

from apps.customers.models import Customer
from apps.payments.models import Payment
from apps.payments.services import apply_success
from conftest import login

pytestmark = pytest.mark.django_db
MAC = "AA:BB:CC:00:11:22"


def url(spot, suffix=""):
    return f"/api/v1/businesses/{spot.business.id}/customers{suffix}"


def locked(mac, nas) -> bool:
    with connection.cursor() as cursor:
        cursor.execute("SELECT radius_device_locked(%s, %s)", [mac, nas])
        return cursor.fetchone()[0]


def test_blocked_phone_is_refused_by_radius_and_portal(api, client, hotspot):
    login(api, hotspot.owner)
    response = api.post(
        url(hotspot, "/blocked-devices"), {"mac": "aa-bb-cc-00-11-22"}, format="json"
    )
    assert response.status_code == 201 and response.json()["mac"] == MAC
    assert locked(MAC, hotspot.device.tunnel_ip)
    assert locked(MAC, hotspot.device.tunnel_ip_secondary)
    assert not locked("AA:BB:CC:00:11:99", hotspot.device.tunnel_ip)
    check = client.post(
        "/p/api/vouchers/check",
        {"location_id": str(hotspot.location.id), "code": hotspot.voucher.code, "mac": MAC},
        content_type="application/json",
    )
    assert check.json() == {"valid": False, "reason": "blocked"}

    device_id = response.json()["id"]
    assert api.delete(url(hotspot, f"/blocked-devices/{device_id}")).status_code == 204
    assert not locked(MAC, hotspot.device.tunnel_ip)


def test_block_at_one_business_does_not_reach_another(
    api, hotspot, make_business, make_location, make_device
):
    other = make_business(name="Other")
    other_device = make_device(other, make_location(other))
    login(api, hotspot.owner)
    api.post(url(hotspot, "/blocked-devices"), {"mac": MAC}, format="json")
    assert not locked(MAC, other_device.tunnel_ip)


def test_bad_mac_is_refused(api, hotspot):
    login(api, hotspot.owner)
    response = api.post(url(hotspot, "/blocked-devices"), {"mac": "nope"}, format="json")
    assert response.json()["error"]["code"] == "invalid_mac"


def test_customer_detail_shows_purchases_and_usage(api, hotspot):
    customer = Customer.objects.create(business=hotspot.business, phone="+255754000333")
    payment = Payment.objects.create(
        business=hotspot.business,
        reference="SHUSAGE00001",
        provider="fake",
        msisdn=customer.phone,
        customer=customer,
        amount_tzs=1000,
        package=hotspot.package,
        location=hotspot.location,
        portal_token_hash="x",
        expires_at=timezone.now(),
        status="pending",
    )
    payment = apply_success(payment.pk, source="test", amount_tzs=1000)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                                 acctstarttime, acctsessiontime, acctinputoctets, acctoutputoctets)
            VALUES ('c1', 'c1', %s, %s, now(), 900, 100, 2000)
            """,
            [payment.voucher.code, hotspot.device.tunnel_ip],
        )
    login(api, hotspot.owner)
    body = api.get(url(hotspot, f"/{customer.id}")).json()
    assert body["purchases"] == 1 and body["history"][0]["reference"] == "SHUSAGE00001"
    assert body["usage"] == {
        "sessions": 1,
        "seconds": 900,
        "upload_bytes": 100,
        "download_bytes": 2000,
    }
