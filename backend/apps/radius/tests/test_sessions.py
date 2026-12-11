from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.devices.drivers.fake import FakeDriver
from apps.radius import sessions
from apps.radius.models import Radacct
from apps.tenancy.models import BusinessMember
from apps.vouchers.models import Voucher
from conftest import login

pytestmark = pytest.mark.django_db


def open_session(
    spot,
    *,
    unique="u1",
    seconds=0,
    octets=0,
    started_minutes_ago=0,
    updated_minutes_ago=0,
    voucher=None,
):
    voucher = voucher or spot.voucher
    now = timezone.now()
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                acctstarttime, acctupdatetime, acctsessiontime, acctinputoctets,
                acctoutputoctets, callingstationid)
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, 0, 'AA:BB:CC:DD:EE:01')
            """,
            [
                unique,
                unique,
                voucher.code,
                spot.device.tunnel_ip,
                now - timedelta(minutes=started_minutes_ago),
                now - timedelta(minutes=updated_minutes_ago),
                seconds,
                octets,
            ],
        )
    return Radacct.objects.get(acctuniqueid=unique)


def test_rollup_marks_used_and_ends_the_session(hotspot):
    FakeDriver.disconnects = []
    open_session(hotspot, seconds=3 * 3600, started_minutes_ago=180)
    result = sessions.usage_rollup()
    voucher = Voucher.all_objects.get(pk=hotspot.voucher.pk)
    assert voucher.used_seconds >= 3 * 3600
    assert voucher.status == "used"
    assert result["finished"] == 1
    assert FakeDriver.disconnects == [(str(hotspot.device.id), hotspot.voucher.code)]


def test_rollup_counts_data_against_the_limit(hotspot, make_package, make_voucher):
    package = make_package(
        hotspot.business, locations=[hotspot.location], data_limit_bytes=1024**3, name="1GB"
    )
    voucher = make_voucher(hotspot.business, package)
    open_session(hotspot, voucher=voucher, unique="d1", octets=1024**3)
    sessions.usage_rollup()
    voucher.refresh_from_db()
    assert voucher.used_bytes == 1024**3 and voucher.status == "used"


def test_rollup_leaves_vouchers_with_time_left(hotspot):
    open_session(hotspot, seconds=600, started_minutes_ago=10)
    sessions.usage_rollup()
    voucher = Voucher.all_objects.get(pk=hotspot.voucher.pk)
    assert voucher.status == "active" and 600 <= voucher.used_seconds < 700


def test_stale_sessions_are_closed(hotspot):
    open_session(hotspot, unique="old", started_minutes_ago=40, updated_minutes_ago=20)
    open_session(hotspot, unique="new", started_minutes_ago=5, updated_minutes_ago=1)
    assert sessions.close_stale_sessions() == 1
    assert Radacct.objects.get(acctuniqueid="old").acctterminatecause == "Stale-Session"
    assert Radacct.objects.get(acctuniqueid="new").acctstoptime is None


def test_session_api_lists_and_ends_sessions(api, hotspot):
    FakeDriver.disconnects = []
    session = open_session(hotspot)
    login(api, hotspot.owner)
    base = f"/api/v1/businesses/{hotspot.business.id}/sessions"
    active = api.get(f"{base}/active").json()
    assert [row["voucher_code"] for row in active] == [hotspot.voucher.code]
    assert active[0]["device_name"] == hotspot.device.name
    history = api.get(f"{base}?voucher_id={hotspot.voucher.id}").json()["results"]
    assert len(history) == 1
    response = api.post(f"{base}/{session.radacctid}/disconnect")
    assert response.status_code == 200
    assert FakeDriver.disconnects
    assert AuditLog.objects.filter(action="session.ended").exists()


def test_other_business_cannot_end_my_session(api, hotspot, make_business):
    session = open_session(hotspot)
    other = make_business()
    login(api, BusinessMember.objects.for_business(other).get().user)
    response = api.post(f"/api/v1/businesses/{other.id}/sessions/{session.radacctid}/disconnect")
    assert response.status_code == 404


def test_cashier_cannot_see_sessions(api, hotspot, make_user, add_member):
    cashier = make_user()
    add_member(hotspot.business, cashier, BusinessMember.Role.CASHIER)
    login(api, cashier)
    assert api.get(f"/api/v1/businesses/{hotspot.business.id}/sessions/active").status_code == 403


@pytest.mark.parametrize("param", ["voucher_id", "device_id", "location_id"])
def test_session_history_rejects_a_non_uuid_filter_with_400(api, hotspot, param):
    login(api, hotspot.owner)
    base = f"/api/v1/businesses/{hotspot.business.id}/sessions"
    response = api.get(f"{base}?{param}=not-a-uuid")
    assert response.status_code == 400
    assert response.json()["error"]["code"] == "validation_error"
