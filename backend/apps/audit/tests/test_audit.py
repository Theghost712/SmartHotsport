import pytest
from django.db import DatabaseError, transaction

from apps.audit import services
from apps.audit.models import AuditLog
from conftest import login

pytestmark = pytest.mark.django_db


def test_audit_rows_cannot_be_updated(make_user):
    entry = services.record("test.action", actor=make_user())
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).update(action="tampered")


def test_audit_rows_cannot_be_deleted(make_user):
    entry = services.record("test.action", actor=make_user())
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).delete()


def test_super_admin_lists_and_filters_audit_log(super_admin_client, make_business):
    business = make_business()
    services.record("business.something", business=business)
    services.record("other.thing")
    response = super_admin_client.get(f"/api/v1/admin/audit-logs?business_id={business.id}")
    assert response.status_code == 200
    assert [row["action"] for row in response.json()["results"]] == ["business.something"]


def test_bad_business_id_filter_is_a_validation_error(super_admin_client):
    response = super_admin_client.get("/api/v1/admin/audit-logs?business_id=nope")
    assert response.status_code == 400


def test_non_admin_cannot_read_audit_log(api, make_user):
    login(api, make_user(), mfa=True)
    assert api.get("/api/v1/admin/audit-logs").status_code == 403
