import pytest

from apps.audit.models import AuditLog
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db
Role = BusinessMember.Role


def owner_of(business):
    return BusinessMember.objects.for_business(business).get(role=Role.OWNER).user


def test_owner_creates_and_lists_locations(api, make_business):
    business = make_business()
    login(api, owner_of(business))
    url = f"/api/v1/businesses/{business.id}/locations"
    response = api.post(url, {"name": "Kariakoo", "address": "Kariakoo Market"}, format="json")
    assert response.status_code == 201, response.json()
    assert response.json()["status"] == "active"
    assert [row["name"] for row in api.get(url).json()] == ["Kariakoo"]


def test_duplicate_name_conflicts(api, make_business, make_location):
    business = make_business()
    make_location(business, name="Mwenge")
    login(api, owner_of(business))
    response = api.post(
        f"/api/v1/businesses/{business.id}/locations",
        {"name": "Mwenge", "address": "x"},
        format="json",
    )
    assert response.status_code == 409
    assert response.json()["error"]["code"] == "location_name_taken"


def test_deactivation_is_audited(api, make_business, make_location):
    business = make_business()
    location = make_location(business)
    login(api, owner_of(business))
    response = api.patch(
        f"/api/v1/businesses/{business.id}/locations/{location.id}",
        {"status": "inactive"},
        format="json",
    )
    assert response.json()["status"] == "inactive"
    assert AuditLog.objects.filter(action="location.deactivated").exists()


def test_cashier_reads_but_cannot_create(api, make_business, make_user, add_member):
    business = make_business()
    cashier = make_user()
    add_member(business, cashier, Role.CASHIER)
    login(api, cashier)
    url = f"/api/v1/businesses/{business.id}/locations"
    assert api.get(url).status_code == 200
    assert api.post(url, {"name": "x", "address": "y"}, format="json").status_code == 403


def test_each_location_links_to_its_wifi_page(api, make_business, make_location, settings):
    settings.PORTAL_BASE_URL = "https://wifi.example.tz"
    business = make_business()
    location = make_location(business)
    login(api, owner_of(business))
    rows = api.get(f"/api/v1/businesses/{business.id}/locations").json()
    assert [row["portal_url"] for row in rows] == [f"https://wifi.example.tz/p/{location.id}/"]
