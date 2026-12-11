"""Support tickets between businesses and the platform team."""

import pytest

from apps.accounts.models import User
from apps.notifications.models import Notice, OutboxMessage
from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db


def test_owner_opens_support_answers_owner_is_told(api, hotspot, super_admin_client):
    login(api, hotspot.owner)
    base = f"/api/v1/businesses/{hotspot.business.id}/tickets"
    created = api.post(base, {"subject": "Router offline", "body": "Since 9am."}, format="json")
    assert created.status_code == 201 and created.json()["status"] == "open"
    ticket_id = created.json()["id"]

    queue = super_admin_client.get("/api/v1/admin/tickets", {"status": "open"}).json()["results"]
    assert [t["id"] for t in queue] == [ticket_id]
    answered = super_admin_client.post(
        f"/api/v1/admin/tickets/{ticket_id}", {"body": "Power it off and on."}, format="json"
    ).json()
    assert answered["status"] == "answered" and answered["messages"][-1]["from_support"]
    assert OutboxMessage.objects.filter(recipient=hotspot.owner.phone).exists()
    assert Notice.objects.filter(business=hotspot.business, code="ticket_answered").exists()

    reply = api.post(f"{base}/{ticket_id}", {"body": "Works now, thanks."}, format="json")
    assert reply.json()["status"] == "open" and len(reply.json()["messages"]) == 3
    closed = super_admin_client.post(f"/api/v1/admin/tickets/{ticket_id}/close").json()
    assert closed["status"] == "closed"


def test_support_admin_can_answer_with_two_factor(hotspot, make_user):
    from rest_framework.test import APIClient

    support = make_user(platform_role=User.PlatformRole.SUPPORT)
    client = login(APIClient(), support, mfa=True)
    assert client.get("/api/v1/admin/tickets").status_code == 200
    assert client.get("/api/v1/admin/businesses").status_code == 403  # super admin only
    no_mfa = login(APIClient(), support)
    assert no_mfa.get("/api/v1/admin/tickets").json()["error"]["code"] == "mfa_required"


def test_cashier_cannot_open_tickets(api, hotspot, make_user, add_member):
    cashier = make_user()
    add_member(hotspot.business, cashier, BusinessMember.Role.CASHIER)
    login(api, cashier)
    url = f"/api/v1/businesses/{hotspot.business.id}/tickets"
    assert api.post(url, {"subject": "x", "body": "y"}, format="json").status_code == 403
