"""The login decision and accounting triggers that FreeRADIUS relies on (SDD 6.1 to 6.3)."""

from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.radius.models import Radacct
from apps.vouchers.models import Voucher, VoucherEvent

pytestmark = pytest.mark.django_db


def check(code, nas_ip):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT attribute, op, value FROM radius_check WHERE username = %s AND nas_ip = %s",
            [code, nas_ip],
        )
        return {row[0]: row[2] for row in cursor.fetchall()}


def reply(code, nas_ip):
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT attribute, value FROM radius_reply WHERE username = %s AND nas_ip = %s",
            [code, nas_ip],
        )
        return dict(cursor.fetchall())


def start_session(voucher, device, *, unique="s1", nas=None, at=None):
    at = at or timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                                 acctstarttime, acctupdatetime, acctsessiontime,
                                 acctinputoctets, acctoutputoctets, callingstationid)
            VALUES (%s, %s, %s, %s, %s, %s, 0, 0, 0, 'AA:BB:CC:DD:EE:FF')
            """,
            [unique, unique, voucher.code, nas or device.tunnel_ip, at, at],
        )


def test_valid_voucher_gets_password_and_limits(hotspot):
    code, nas = hotspot.voucher.code, hotspot.device.tunnel_ip
    assert check(code, nas) == {"Cleartext-Password": code, "Simultaneous-Use": "1"}
    attributes = reply(code, nas)
    assert attributes["Session-Timeout"] == str(3 * 3600)  # usage time < validity
    assert attributes["Idle-Timeout"] == "600"  # connected-time package
    assert attributes["Mikrotik-Rate-Limit"] == "1024k/2048k"  # upload/download
    assert attributes["Port-Limit"] == "1"
    assert attributes["Acct-Interim-Interval"] == "300"
    assert "Mikrotik-Total-Limit" not in attributes  # unlimited data


def test_secondary_server_address_also_works(hotspot):
    assert check(hotspot.voucher.code, hotspot.device.tunnel_ip_secondary)


def test_data_limit_split_into_gigawords(hotspot, make_package, make_voucher):
    package = make_package(
        hotspot.business,
        locations=[hotspot.location],
        data_limit_bytes=10 * 1024**3,
        time_counting="elapsed",
        usage_seconds=None,
        validity_seconds=7 * 24 * 3600,
    )
    voucher = make_voucher(hotspot.business, package)
    attributes = reply(voucher.code, hotspot.device.tunnel_ip)
    assert (
        int(attributes["Mikrotik-Total-Limit-Gigawords"]) * 2**32
        + int(attributes["Mikrotik-Total-Limit"])
        == 10 * 1024**3
    )
    assert "Idle-Timeout" not in attributes


def test_router_of_another_business_is_refused(hotspot, make_business, make_location, make_device):
    other = make_business()
    foreign_router = make_device(other, make_location(other))
    assert check(hotspot.voucher.code, foreign_router.tunnel_ip) == {}


@pytest.mark.parametrize(
    "change",
    [
        "voucher_suspended",
        "voucher_refunded",
        "business_suspended",
        "location_inactive",
        "device_removed",
        "not_offered_here",
        "deadline_passed",
        "data_used_up",
    ],
)
def test_refusals(hotspot, change):
    voucher = hotspot.voucher
    if change == "voucher_suspended":
        Voucher.all_objects.filter(pk=voucher.pk).update(status="suspended")
    elif change == "voucher_refunded":
        Voucher.all_objects.filter(pk=voucher.pk).update(status="sold")
        Voucher.all_objects.filter(pk=voucher.pk).update(status="refunded")
    elif change == "business_suspended":
        hotspot.business.status = "suspended"
        hotspot.business.save()
    elif change == "location_inactive":
        hotspot.location.status = "inactive"
        hotspot.location.save()
    elif change == "device_removed":
        hotspot.device.status = "removed"
        hotspot.device.save()
    elif change == "not_offered_here":
        hotspot.package.offers.all().delete()
    elif change == "deadline_passed":
        Voucher.all_objects.filter(pk=voucher.pk).update(
            activation_deadline_at=timezone.now() - timedelta(minutes=1)
        )
    elif change == "data_used_up":
        terms = {**voucher.terms, "data_limit_bytes": 1000}
        Voucher.all_objects.filter(pk=voucher.pk).update(terms=terms, used_bytes=1000)
    assert check(voucher.code, hotspot.device.tunnel_ip) == {}


def test_first_session_activates_printed_voucher(hotspot):
    start_session(hotspot.voucher, hotspot.device)
    voucher = Voucher.all_objects.get(pk=hotspot.voucher.pk)
    assert voucher.status == "active"
    assert voucher.channel == "printed"
    assert voucher.sold_at == voucher.first_login_at
    assert voucher.expires_at - voucher.first_login_at == timedelta(hours=24)
    row = Radacct.objects.get(acctuniqueid="s1")
    assert (row.business_id, row.device_id, row.voucher_id) == (
        hotspot.business.id,
        hotspot.device.id,
        voucher.id,
    )
    # Both events share now() inside the test transaction, so find it by status, not time.
    event = VoucherEvent.objects.get(voucher=voucher, to_status="active")
    assert (event.from_status, event.reason) == ("available", "first_login")


def test_elapsed_package_expires_after_usage_time(hotspot, make_package, make_voucher):
    package = make_package(
        hotspot.business,
        locations=[hotspot.location],
        time_counting="elapsed",
        usage_seconds=3600,
        validity_seconds=3600,
    )
    voucher = make_voucher(hotspot.business, package)
    start_session(voucher, hotspot.device, unique="e1")
    voucher.refresh_from_db()
    assert voucher.expires_at - voucher.first_login_at == timedelta(hours=1)


def test_second_session_does_not_restart_the_clock(hotspot):
    earlier = timezone.now() - timedelta(hours=2)
    start_session(hotspot.voucher, hotspot.device, unique="a", at=earlier)
    start_session(hotspot.voucher, hotspot.device, unique="b")
    voucher = Voucher.all_objects.get(pk=hotspot.voucher.pk)
    assert abs((voucher.first_login_at - earlier).total_seconds()) < 1


def test_session_on_unknown_router_is_kept_unlinked(hotspot):
    start_session(hotspot.voucher, hotspot.device, nas="10.88.250.250")
    row = Radacct.objects.get(acctuniqueid="s1")
    assert row.business_id is None and row.voucher_id is None
    assert Voucher.all_objects.get(pk=hotspot.voucher.pk).status == "available"


def test_lockout_after_five_rejects(hotspot):
    with connection.cursor() as cursor:
        for _ in range(5):
            cursor.execute(
                "INSERT INTO radpostauth (username, reply, callingstationid, nasipaddress)"
                " VALUES ('WRONG', 'Access-Reject', 'AA:AA:AA:AA:AA:AA', %s)",
                [hotspot.device.tunnel_ip],
            )
        cursor.execute(
            "SELECT radius_device_locked('AA:AA:AA:AA:AA:AA', %s),"
            " radius_device_locked('BB:BB:BB:BB:BB:BB', %s)",
            [hotspot.device.tunnel_ip, hotspot.device.tunnel_ip],
        )
        assert cursor.fetchone() == (True, False)


def test_partitions_exist_for_this_and_next_month():
    with connection.cursor() as cursor:
        cursor.execute("SELECT count(*) FROM pg_inherits WHERE inhparent = 'radacct'::regclass")
        assert cursor.fetchone()[0] >= 4  # default + previous, current, next months
