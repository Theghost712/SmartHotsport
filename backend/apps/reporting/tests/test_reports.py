"""Reports from the ledger, payments and accounting (FR-109 to FR-118)."""

import pytest
from django.db import connection
from django.utils import timezone

from apps.ledger import services as ledger
from apps.payments.models import MerchantAccount, Payment
from apps.payments.services import apply_success
from apps.tenancy.models import BusinessMember
from apps.vouchers.models import Voucher
from conftest import login

pytestmark = pytest.mark.django_db


def _online_sale(spot, amount=1000, ref="SHREPORT0001"):
    payment = Payment.objects.create(
        business=spot.business,
        reference=ref,
        provider="fake",
        msisdn="+255754000111",
        amount_tzs=amount,
        package=spot.package,
        location=spot.location,
        portal_token_hash="x",
        expires_at=timezone.now(),
        status="pending",
    )
    return apply_success(payment.pk, source="test", amount_tzs=amount)


@pytest.fixture
def spot(hotspot):
    MerchantAccount.objects.create(
        business=hotspot.business,
        provider="fake",
        external_merchant_id="M",
        credentials_enc="",
        status="verified",
        verified_at=timezone.now(),
    )
    return hotspot


def url(spot, path):
    return f"/api/v1/businesses/{spot.business.id}/{path}"


def test_sales_report_separates_gross_refunds_and_net(api, spot):
    _online_sale(spot)
    printed = Voucher.all_objects.filter(pk=spot.voucher.pk)
    printed.update(
        status="active", channel="printed", sold_at=timezone.now(), first_login_at=timezone.now()
    )
    ledger.post_printed_sales()
    second = _online_sale(spot, ref="SHREPORT0002")
    from apps.payments import refunds

    refunds.request_refund(
        actor=spot.owner,
        business=spot.business,
        payment_id=second.pk,
        method="manual",
        reason="test",
    )
    login(api, spot.owner)
    body = api.get(url(spot, "reports/sales"), {"group_by": "channel"}).json()
    by_channel = {row["label"]: row for row in body["rows"]}
    assert by_channel["online"]["gross_tzs"] == 2000
    assert by_channel["online"]["refunds_tzs"] == 1000
    assert by_channel["online"]["net_tzs"] == 1000
    assert by_channel["printed"]["gross_tzs"] == 1000
    assert body["totals"] == {
        "sales": 3,
        "gross_tzs": 3000,
        "refunds_tzs": 1000,
        "commissions_tzs": 0,
        "net_tzs": 2000,
    }


def test_sales_by_day_location_package_and_method(api, spot):
    _online_sale(spot)
    login(api, spot.owner)
    today = timezone.localdate().isoformat()
    assert api.get(url(spot, "reports/sales")).json()["rows"][0]["key"] == today
    for group, label in [
        ("location", spot.location.name),
        ("package", spot.package.name),
        ("method", "fake"),
        ("month", today[:8] + "01"),
    ]:
        rows = api.get(url(spot, "reports/sales"), {"group_by": group}).json()["rows"]
        assert rows[0]["label"] == label, group


def test_cashier_sees_only_own_sales_and_no_payment_report(
    api, spot, make_user, add_member, make_voucher
):
    cashier = make_user()
    add_member(spot.business, cashier, BusinessMember.Role.CASHIER)
    mine = make_voucher(spot.business, spot.package)
    Voucher.all_objects.filter(pk=mine.pk).update(
        created_by=cashier,
        status="active",
        channel="printed",
        sold_at=timezone.now(),
        first_login_at=timezone.now(),
    )
    Voucher.all_objects.filter(pk=spot.voucher.pk).update(
        status="active", channel="printed", sold_at=timezone.now(), first_login_at=timezone.now()
    )
    ledger.post_printed_sales()
    login(api, cashier)
    assert api.get(url(spot, "reports/sales")).json()["totals"]["sales"] == 1
    assert api.get(url(spot, "reports/payments")).status_code == 403
    assert api.get(url(spot, "overview")).status_code == 403


def test_payments_report_counts_outcomes(api, spot):
    _online_sale(spot)
    Payment.objects.create(
        business=spot.business,
        reference="SHFAILED0001",
        provider="fake",
        msisdn="+255754000222",
        amount_tzs=500,
        package=spot.package,
        location=spot.location,
        portal_token_hash="x",
        expires_at=timezone.now(),
        status="failed",
    )
    login(api, spot.owner)
    totals = api.get(url(spot, "reports/payments")).json()["totals"]
    assert totals["attempts"] == 2 and totals["successful"] == 1 and totals["failed"] == 1
    assert totals["amount_tzs"] == 1000 and totals["success_rate"] == 0.5
    by_location = api.get(url(spot, "reports/payments"), {"group_by": "location"}).json()
    assert by_location["rows"][0]["label"] == spot.location.name


def test_usage_report_from_accounting(api, spot):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                                 acctstarttime, acctupdatetime, acctsessiontime,
                                 acctinputoctets, acctoutputoctets)
            VALUES ('u1', 'u1', %s, %s, now(), now(), 600, 1000, 5000)
            """,
            [spot.voucher.code, spot.device.tunnel_ip],
        )
    login(api, spot.owner)
    body = api.get(url(spot, "reports/usage"), {"group_by": "device"}).json()
    assert body["rows"][0]["label"] == spot.device.name
    assert body["totals"]["sessions"] == 1 and body["totals"]["download_bytes"] == 5000


def test_csv_and_pdf_exports_are_audited(api, spot):
    _online_sale(spot)
    login(api, spot.owner)
    csv = api.get(url(spot, "reports/sales.csv"))
    assert csv["Content-Type"] == "text/csv"
    lines = csv.content.decode().splitlines()
    assert lines[0].startswith("Group,Sales,Gross") and lines[-1].startswith("Total,1,1000")
    pdf = api.get(url(spot, "reports/payments.pdf"))
    assert pdf.content[:4] == b"%PDF"
    from apps.audit.models import AuditLog

    assert AuditLog.objects.filter(action="report.exported").count() == 2


def test_bad_requests(api, spot):
    login(api, spot.owner)
    assert api.get(url(spot, "reports/profit")).status_code == 404
    assert api.get(url(spot, "reports/sales.xlsx")).status_code == 404
    assert api.get(url(spot, "reports/sales"), {"group_by": "planet"}).status_code == 400
    assert (
        api.get(url(spot, "reports/sales"), {"from": "2027-02-01", "to": "2027-01-01"}).json()[
            "error"
        ]["code"]
        == "validation_error"
    )
    assert (
        api.get(url(spot, "reports/sales"), {"from": "2025-01-01", "to": "2027-01-01"}).status_code
        == 400
    )
    assert api.get(url(spot, "reports/sales"), {"location_id": "nope"}).status_code == 400


def test_overview(api, spot, make_device):
    _online_sale(spot)
    make_device(spot.business, spot.location, status="offline", name="Back room")
    login(api, spot.owner)
    body = api.get(url(spot, "overview")).json()
    assert body["today"]["net_tzs"] == 1000 and body["today"]["sales"] == 1
    assert len(body["sales_7_days"]) == 7
    assert body["devices"] == {"online": 1, "offline": 1, "pending": 0}
    assert {a["code"] for a in body["alerts"]} == {"device_offline"}


def test_admin_summary(spot, super_admin_client):
    _online_sale(spot)
    body = super_admin_client.get("/api/v1/admin/reports/summary").json()
    assert body["online_payments"] == 1 and body["online_payments_tzs"] == 1000
    assert body["businesses"]["active"] >= 1
