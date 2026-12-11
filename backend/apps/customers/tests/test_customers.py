"""Customer list, block, export and deletion (FR-095 to FR-100, FR-170)."""

import pytest

from apps.audit.models import AuditLog
from apps.customers.models import Customer
from apps.payments.models import Payment
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db


@pytest.fixture
def customer(hotspot):
    return Customer.objects.create(business=hotspot.business, phone="+255754123456")


def url(hotspot, suffix=""):
    return f"/api/v1/businesses/{hotspot.business.id}/customers{suffix}"


def test_owner_lists_customers_with_masked_numbers(api, hotspot, customer):
    login(api, hotspot.owner)
    (row,) = api.get(url(hotspot)).json()["results"]
    assert row["phone"] == "***456" and row["purchases"] == 0


def test_search_by_number(api, hotspot, customer):
    login(api, hotspot.owner)
    rows = api.get(url(hotspot), {"phone": "0754 123 456"}).json()["results"]
    assert [r["id"] for r in rows] == [str(customer.id)]


def test_block_and_unblock(api, hotspot, customer):
    login(api, hotspot.owner)
    blocked = api.post(url(hotspot, f"/{customer.id}/block"), {"reason": "Abuse"}, format="json")
    assert blocked.json()["blocked_at"] is not None
    unblocked = api.post(url(hotspot, f"/{customer.id}/block"), {"blocked": False}, format="json")
    assert unblocked.json()["blocked_at"] is None
    assert AuditLog.objects.filter(action="customer.blocked").exists()


def test_export_holds_full_number_and_is_audited(api, hotspot, customer):
    login(api, hotspot.owner)
    response = api.post(url(hotspot, f"/{customer.id}/export"))
    assert response.status_code == 200
    assert response.json()["phone"] == "+255754123456"
    assert response.json()["purchases"] == []
    assert AuditLog.objects.filter(action="customer.data_exported").exists()


def test_manager_cannot_export(api, hotspot, customer, make_user, add_member):
    manager = make_user()
    add_member(hotspot.business, manager, BusinessMember.Role.MANAGER)
    login(api, manager)
    assert api.post(url(hotspot, f"/{customer.id}/export")).status_code == 403


def test_delete_personal_data_keeps_sales_without_the_number(api, hotspot, customer):
    payment = Payment.objects.create(
        business=hotspot.business,
        reference="SHDELETE0001",
        provider="fake",
        msisdn=customer.phone,
        customer=customer,
        amount_tzs=1000,
        package=hotspot.package,
        location=hotspot.location,
        portal_token_hash="x",
        expires_at=customer.created_at,
        status="failed",
    )
    login(api, hotspot.owner)
    assert api.delete(url(hotspot, f"/{customer.id}/personal-data")).status_code == 204
    customer.refresh_from_db()
    payment.refresh_from_db()
    assert customer.phone is None and customer.data_deleted_at is not None
    assert payment.msisdn == "deleted" and payment.amount_tzs == 1000
    assert AuditLog.objects.filter(action="customer.data_deleted").exists()
