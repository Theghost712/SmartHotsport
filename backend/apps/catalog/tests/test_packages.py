import pytest

from apps.audit.models import AuditLog
from apps.catalog.models import Package
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db
Role = BusinessMember.Role

STANDARD = {
    "name": "Standard",
    "price_tzs": 1000,
    "usage_seconds": 3 * 3600,
    "time_counting": "connected",
    "validity_seconds": 24 * 3600,
    "download_kbps": 2048,
    "upload_kbps": 512,
}


@pytest.fixture
def owner_client(api, make_business):
    business = make_business()
    login(api, BusinessMember.objects.for_business(business).get().user)
    api.business = business
    return api


def test_create_package_offered_at_locations(owner_client, make_location):
    business = owner_client.business
    location = make_location(business)
    response = owner_client.post(
        f"/api/v1/businesses/{business.id}/packages",
        {**STANDARD, "location_ids": [str(location.id)]},
        format="json",
    )
    assert response.status_code == 201, response.json()
    body = response.json()
    assert body["location_ids"] == [str(location.id)]
    assert body["device_limit"] == 1
    assert body["activation_deadline_days"] == 90


def test_usage_longer_than_validity_is_refused(owner_client):
    business = owner_client.business
    response = owner_client.post(
        f"/api/v1/businesses/{business.id}/packages",
        {**STANDARD, "usage_seconds": 2 * 24 * 3600},
        format="json",
    )
    assert response.json()["error"]["code"] == "usage_exceeds_validity"


def test_location_of_another_business_is_refused(owner_client, make_business, make_location):
    other_location = make_location(make_business())
    business = owner_client.business
    response = owner_client.post(
        f"/api/v1/businesses/{business.id}/packages",
        {**STANDARD, "location_ids": [str(other_location.id)]},
        format="json",
    )
    assert response.json()["error"]["code"] == "unknown_location"


def test_price_change_is_audited_and_archive_freezes(owner_client, make_package):
    business = owner_client.business
    package = make_package(business)
    url = f"/api/v1/businesses/{business.id}/packages/{package.id}"
    assert owner_client.patch(url, {"price_tzs": 1500}, format="json").status_code == 200
    entry = AuditLog.objects.get(action="package.price_changed")
    assert entry.details["before"] == {"price_tzs": 1000}
    assert owner_client.post(f"{url}/archive").json()["status"] == "archived"
    response = owner_client.patch(url, {"price_tzs": 2000}, format="json")
    assert response.json()["error"]["code"] == "package_archived"
    listed = owner_client.get(f"/api/v1/businesses/{business.id}/packages").json()
    assert listed == []


def test_database_enforces_time_bound(make_business):
    from django.db import IntegrityError

    business = make_business()
    with pytest.raises(IntegrityError):
        Package.objects.create(
            business=business, **{**STANDARD, "validity_seconds": 0, "usage_seconds": None}
        )


def test_terms_snapshot_has_every_limit(make_business, make_package):
    terms = make_package(make_business(), data_limit_bytes=10 * 1024**3).terms()
    assert terms["data_limit_bytes"] == 10 * 1024**3
    assert set(terms) >= {"price_tzs", "usage_seconds", "validity_seconds", "device_limit"}


def test_cashier_can_list_but_not_create(api, make_business, make_user, add_member):
    business = make_business()
    cashier = make_user()
    add_member(business, cashier, Role.CASHIER)
    login(api, cashier)
    url = f"/api/v1/businesses/{business.id}/packages"
    assert api.get(url).status_code == 200
    assert api.post(url, STANDARD, format="json").status_code == 403
