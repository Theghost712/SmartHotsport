"""Super admin suspends and reactivates accounts (FR-007)."""

import pytest
from rest_framework.test import APIClient

from conftest import PASSWORD, login

pytestmark = pytest.mark.django_db


def test_suspended_user_is_signed_out_and_cannot_sign_in(super_admin_client, make_user):
    user = make_user()
    session = login(APIClient(), user)
    assert session.get("/api/v1/auth/me").status_code == 200
    response = super_admin_client.post(
        f"/api/v1/admin/users/{user.id}/suspend", {"reason": "Fraud report"}, format="json"
    )
    assert response.status_code == 200 and response.json()["is_active"] is False
    assert session.get("/api/v1/auth/me").status_code == 401
    fresh = APIClient()
    token = fresh.get("/api/v1/auth/csrf").json()["csrf_token"]
    refused = fresh.post(
        "/api/v1/auth/login",
        {"phone": user.phone, "password": PASSWORD},
        format="json",
        HTTP_X_CSRFTOKEN=token,
    )
    assert refused.status_code == 401
    super_admin_client.post(f"/api/v1/admin/users/{user.id}/reactivate", {}, format="json")
    assert login(APIClient(), user).get("/api/v1/auth/me").status_code == 200


def test_suspension_needs_a_reason_and_spares_yourself(super_admin_client, make_user):
    user = make_user()
    assert (
        super_admin_client.post(f"/api/v1/admin/users/{user.id}/suspend", {}, format="json").json()[
            "error"
        ]["code"]
        == "reason_required"
    )
    own = super_admin_client.post(
        f"/api/v1/admin/users/{super_admin_client.user.id}/suspend", {"reason": "x"}, format="json"
    )
    assert own.json()["error"]["code"] == "cannot_suspend_self"


def test_list_finds_by_phone(super_admin_client, make_user):
    user = make_user()
    rows = super_admin_client.get("/api/v1/admin/users", {"phone": user.phone}).json()["results"]
    assert [r["id"] for r in rows] == [str(user.id)]


def test_owner_cannot_use_admin_users(api, make_user):
    login(api, make_user(), mfa=True)
    assert api.get("/api/v1/admin/users").status_code == 403
