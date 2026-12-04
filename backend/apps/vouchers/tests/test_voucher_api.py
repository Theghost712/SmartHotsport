import re
from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.tenancy.models import BusinessMember
from apps.vouchers import services
from apps.vouchers.models import Voucher, VoucherEvent
from conftest import login

pytestmark = pytest.mark.django_db
Role = BusinessMember.Role


@pytest.fixture
def owner(api, hotspot):
    login(api, hotspot.owner)
    api.base = f"/api/v1/businesses/{hotspot.business.id}"
    return api


def test_cashier_generates_a_batch_and_prints_it(api, hotspot, make_user, add_member):
    cashier = make_user()
    add_member(hotspot.business, cashier, Role.CASHIER)
    login(api, cashier)
    base = f"/api/v1/businesses/{hotspot.business.id}"
    response = api.post(
        f"{base}/voucher-batches",
        {"package_id": str(hotspot.package.id), "quantity": 30, "note": "Market stall"},
        format="json",
    )
    assert response.status_code == 201, response.json()
    batch_id = response.json()["id"]
    listed = api.get(f"{base}/vouchers?batch_id={batch_id}&limit=100").json()["results"]
    assert len(listed) == 30 and {row["status"] for row in listed} == {"available"}
    pdf = api.get(f"{base}/voucher-batches/{batch_id}/pdf")
    assert pdf.status_code == 200 and pdf["Content-Type"] == "application/pdf"
    assert pdf.content.startswith(b"%PDF")
    assert len(re.findall(rb"/Type /Page\b", pdf.content)) == 2  # 24 cards per page
    assert AuditLog.objects.filter(action="voucher_batch.printed").exists()


def test_batch_limit(owner, hotspot):
    response = owner.post(
        f"{owner.base}/voucher-batches",
        {"package_id": str(hotspot.package.id), "quantity": 5001},
        format="json",
    )
    assert response.status_code == 400


def test_inactive_package_cannot_make_vouchers(owner, hotspot):
    hotspot.package.status = "inactive"
    hotspot.package.save()
    response = owner.post(
        f"{owner.base}/vouchers", {"package_id": str(hotspot.package.id)}, format="json"
    )
    assert response.json()["error"]["code"] == "package_inactive"


def test_search_by_code_and_detail(owner, hotspot):
    code = hotspot.voucher.code
    rows = owner.get(f"{owner.base}/vouchers?code={code[:5].lower()}-{code[5:]}").json()["results"]
    assert [row["code"] for row in rows] == [code]
    detail = owner.get(f"{owner.base}/vouchers/{hotspot.voucher.id}").json()
    assert detail["seconds_left"] == 3 * 3600
    assert detail["events"][0]["to_status"] == "available"
    assert detail["terms"]["price_tzs"] == 1000


def test_suspend_needs_owner_or_manager(api, hotspot, make_user, add_member):
    cashier = make_user()
    add_member(hotspot.business, cashier, Role.CASHIER)
    login(api, cashier)
    url = f"/api/v1/businesses/{hotspot.business.id}/vouchers/{hotspot.voucher.id}/suspend"
    assert api.post(url, {"reason": "x"}, format="json").status_code == 403


def test_suspend_and_restore_round_trip(owner, hotspot):
    url = f"{owner.base}/vouchers/{hotspot.voucher.id}"
    assert (
        owner.post(f"{url}/suspend", {"reason": "Fraud check"}, format="json").json()["status"]
        == "suspended"
    )
    assert owner.post(f"{url}/restore").json()["status"] == "available"
    assert owner.post(f"{url}/restore").json()["error"]["code"] == "not_suspended"


def test_expiry_job(hotspot, make_voucher):
    stale = make_voucher(hotspot.business, hotspot.package)
    Voucher.all_objects.filter(pk=stale.pk).update(
        activation_deadline_at=timezone.now() - timedelta(seconds=1)
    )
    assert services.expire_vouchers() == 1
    assert Voucher.all_objects.get(pk=stale.pk).status == "expired"
    assert VoucherEvent.objects.filter(voucher_id=stale.pk, reason="expired").exists()
    assert Voucher.all_objects.get(pk=hotspot.voucher.pk).status == "available"
