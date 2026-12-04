import pytest
from rest_framework.test import APIClient

from apps.audit.models import AuditLog
from apps.notifications.models import OutboxMessage
from apps.tenancy.models import Business, BusinessMember, TenantScopeError
from conftest import login

pytestmark = pytest.mark.django_db

Role = BusinessMember.Role
REGISTER = {"name": "Mama Ntilie WiFi", "phone": "0754 111 222", "accept_dpa": True}


class TestRegistration:
    def test_verified_user_registers_pending_business_as_owner(self, api, make_user):
        user = make_user()
        login(api, user)
        response = api.post("/api/v1/businesses", REGISTER, format="json")
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == "pending"
        assert body["role"] == "owner"
        assert body["phone"] == "+255754111222"
        assert body["slug"] == "mama-ntilie-wifi"
        business = Business.objects.get(pk=body["id"])
        assert BusinessMember.objects.for_business(business).get(user=user).role == Role.OWNER
        assert AuditLog.objects.filter(action="business.registered", business=business).exists()

    def test_super_admins_are_notified(self, api, make_user):
        admin = make_user(platform_role="super_admin")
        login(api, make_user())
        api.post("/api/v1/businesses", REGISTER, format="json")
        assert OutboxMessage.objects.filter(recipient=admin.phone).count() == 1

    def test_unverified_phone_cannot_register_a_business(self, api, make_user):
        login(api, make_user(verified=False))
        response = api.post("/api/v1/businesses", REGISTER, format="json")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "phone_not_verified"

    def test_data_processing_agreement_must_be_accepted(self, api, make_user):
        login(api, make_user())
        response = api.post("/api/v1/businesses", {**REGISTER, "accept_dpa": False}, format="json")
        assert response.json()["error"]["code"] == "dpa_not_accepted"

    def test_same_name_gets_a_different_slug(self, api, make_user):
        login(api, make_user())
        first = api.post("/api/v1/businesses", REGISTER, format="json").json()
        second = api.post("/api/v1/businesses", REGISTER, format="json").json()
        assert first["slug"] != second["slug"]

    def test_list_shows_only_my_businesses_with_my_role(
        self, api, make_user, make_business, add_member
    ):
        me = make_user()
        mine = make_business(name="Mine")
        add_member(mine, me, Role.CASHIER)
        make_business(name="Not mine")
        login(api, me)
        rows = api.get("/api/v1/businesses").json()
        assert [(row["name"], row["role"]) for row in rows] == [("Mine", "cashier")]

    def test_anonymous_gets_401(self, api):
        assert api.get("/api/v1/businesses").status_code == 401


class TestBusinessAccess:
    def test_member_reads_business(self, api, make_business, make_user, add_member):
        business = make_business()
        viewer = make_user()
        add_member(business, viewer, Role.VIEWER)
        login(api, viewer)
        response = api.get(f"/api/v1/businesses/{business.id}/")
        assert response.status_code == 200
        assert response.json()["name"] == business.name

    def test_only_owner_edits_business(self, api, make_business, make_user, add_member):
        business = make_business()
        manager = make_user()
        add_member(business, manager, Role.MANAGER)
        login(api, manager)
        response = api.patch(f"/api/v1/businesses/{business.id}/", {"name": "New"}, format="json")
        assert response.status_code == 403

    def test_owner_edit_is_audited(self, api, make_business):
        business = make_business()
        owner = BusinessMember.objects.for_business(business).get().user
        login(api, owner)
        response = api.patch(
            f"/api/v1/businesses/{business.id}/", {"name": "Renamed WiFi"}, format="json"
        )
        assert response.status_code == 200
        entry = AuditLog.objects.get(action="business.updated", business=business)
        assert entry.details["after"] == {"name": "Renamed WiFi"}

    def test_suspended_business_cannot_change(self, api, make_business):
        business = make_business(status=Business.Status.SUSPENDED)
        login(api, BusinessMember.objects.for_business(business).get().user)
        response = api.patch(f"/api/v1/businesses/{business.id}/", {"name": "x"}, format="json")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "business_inactive"
        assert api.get(f"/api/v1/businesses/{business.id}/").status_code == 200

    def test_pending_business_can_edit_its_profile(self, api, make_business):
        business = make_business(status=Business.Status.PENDING)
        login(api, BusinessMember.objects.for_business(business).get().user)
        response = api.patch(
            f"/api/v1/businesses/{business.id}/", {"name": "Still pending"}, format="json"
        )
        assert response.status_code == 200


class TestMembers:
    def _owner_client(self, api, business):
        owner = BusinessMember.objects.for_business(business).get(role=Role.OWNER).user
        return login(api, owner), owner

    def test_owner_adds_member_by_phone(self, api, make_business, make_user):
        business = make_business()
        client, _ = self._owner_client(api, business)
        staff = make_user()
        response = client.post(
            f"/api/v1/businesses/{business.id}/members",
            {"phone": staff.phone, "role": "cashier"},
            format="json",
        )
        assert response.status_code == 201
        assert response.json()["role"] == "cashier"

    def test_adding_unknown_phone_fails(self, api, make_business):
        business = make_business()
        client, _ = self._owner_client(api, business)
        response = client.post(
            f"/api/v1/businesses/{business.id}/members",
            {"phone": "+255754999999", "role": "viewer"},
            format="json",
        )
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "user_not_found"

    def test_adding_existing_member_conflicts(self, api, make_business, make_user, add_member):
        business = make_business()
        staff = make_user()
        add_member(business, staff, Role.VIEWER)
        client, _ = self._owner_client(api, business)
        response = client.post(
            f"/api/v1/businesses/{business.id}/members",
            {"phone": staff.phone, "role": "cashier"},
            format="json",
        )
        assert response.status_code == 409

    def test_last_owner_cannot_be_demoted_or_removed(self, api, make_business):
        business = make_business()
        client, owner = self._owner_client(api, business)
        member = BusinessMember.objects.for_business(business).get(user=owner)
        url = f"/api/v1/businesses/{business.id}/members/{member.id}"
        assert client.patch(url, {"role": "manager"}, format="json").json()["error"]["code"] == (
            "last_owner"
        )
        assert client.delete(url).json()["error"]["code"] == "last_owner"

    def test_owner_can_step_down_once_another_owner_exists(
        self, api, make_business, make_user, add_member
    ):
        business = make_business()
        client, owner = self._owner_client(api, business)
        add_member(business, make_user(), Role.OWNER)
        member = BusinessMember.objects.for_business(business).get(user=owner)
        response = client.patch(
            f"/api/v1/businesses/{business.id}/members/{member.id}",
            {"role": "manager"},
            format="json",
        )
        assert response.status_code == 200

    def test_manager_lists_but_cannot_add(self, api, make_business, make_user, add_member):
        business = make_business()
        manager = make_user()
        add_member(business, manager, Role.MANAGER)
        login(api, manager)
        assert api.get(f"/api/v1/businesses/{business.id}/members").status_code == 200
        response = api.post(
            f"/api/v1/businesses/{business.id}/members",
            {"phone": make_user().phone, "role": "viewer"},
            format="json",
        )
        assert response.status_code == 403

    def test_cashier_cannot_list_members(self, api, make_business, make_user, add_member):
        business = make_business()
        cashier = make_user()
        add_member(business, cashier, Role.CASHIER)
        login(api, cashier)
        assert api.get(f"/api/v1/businesses/{business.id}/members").status_code == 403


class TestAdminApproval:
    def test_approve_pending_business_and_notify_owner(self, super_admin_client, make_business):
        business = make_business(status=Business.Status.PENDING)
        response = super_admin_client.post(f"/api/v1/admin/businesses/{business.id}/approve")
        assert response.status_code == 200
        business.refresh_from_db()
        assert business.status == Business.Status.ACTIVE
        assert business.approved_by == super_admin_client.user
        owner = BusinessMember.objects.for_business(business).get().user
        assert OutboxMessage.objects.filter(recipient=owner.phone).exists()
        assert AuditLog.objects.filter(action="business.approved", business=business).exists()

    def test_approving_twice_is_a_no_op(self, super_admin_client, make_business):
        business = make_business(status=Business.Status.PENDING)
        super_admin_client.post(f"/api/v1/admin/businesses/{business.id}/approve")
        response = super_admin_client.post(f"/api/v1/admin/businesses/{business.id}/approve")
        assert response.status_code == 200
        assert AuditLog.objects.filter(action="business.approved").count() == 1

    def test_deactivated_business_cannot_be_approved(self, super_admin_client, make_business):
        business = make_business(status=Business.Status.DEACTIVATED)
        response = super_admin_client.post(f"/api/v1/admin/businesses/{business.id}/approve")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "invalid_transition"

    def test_suspend_needs_a_reason(self, super_admin_client, make_business):
        business = make_business()
        url = f"/api/v1/admin/businesses/{business.id}/suspend"
        assert super_admin_client.post(url, {}, format="json").json()["error"]["code"] == (
            "reason_required"
        )
        response = super_admin_client.post(url, {"reason": "Unpaid"}, format="json")
        assert response.json()["status"] == "suspended"

    def test_unknown_action_is_404(self, super_admin_client, make_business):
        business = make_business()
        response = super_admin_client.post(f"/api/v1/admin/businesses/{business.id}/delete")
        assert response.status_code == 404

    def test_admin_without_two_factor_session_is_refused(self, make_user, make_business):
        admin = make_user(platform_role="super_admin")
        client = login(APIClient(), admin, mfa=False)
        response = client.get("/api/v1/admin/businesses")
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "mfa_required"

    def test_business_owner_is_not_an_admin(self, api, make_business):
        business = make_business()
        login(api, BusinessMember.objects.for_business(business).get().user, mfa=True)
        assert api.get("/api/v1/admin/businesses").status_code == 403

    def test_list_filters_by_status(self, super_admin_client, make_business):
        make_business(status=Business.Status.PENDING, name="Waiting")
        make_business(name="Running")
        rows = super_admin_client.get("/api/v1/admin/businesses?status=pending").json()["results"]
        assert [row["name"] for row in rows] == ["Waiting"]


class TestTenantManager:
    def test_unscoped_query_is_refused(self):
        with pytest.raises(TenantScopeError):
            list(BusinessMember.objects.all())

    def test_scoped_query_only_sees_one_business(self, make_business):
        first = make_business()
        make_business()
        assert BusinessMember.objects.for_business(first).count() == 1
        assert BusinessMember.all_objects.count() == 2
