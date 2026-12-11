"""Security incidents (FR-172) and SMS counts per business (FR-167)."""

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.notifications import services as outbox
from apps.notifications.backends import LocMemBackend
from apps.notifications.models import OutboxMessage, SmsUsage
from conftest import login

pytestmark = pytest.mark.django_db


def _incident(client, business, **extra):
    body = {
        "title": "Leaked support export",
        "description": "A CSV of customer numbers was sent to the wrong address.",
        "severity": "high",
        "personal_data_involved": True,
        "detected_at": timezone.now().isoformat(),
        "business_ids": [str(business.id)],
        **extra,
    }
    return client.post("/api/v1/admin/incidents", body, format="json")


def test_admin_records_contains_closes_and_notifies(super_admin_client, hotspot):
    created = _incident(super_admin_client, hotspot.business)
    assert created.status_code == 201, created.json()
    incident_id = created.json()["id"]
    contained = super_admin_client.patch(
        f"/api/v1/admin/incidents/{incident_id}",
        {"status": "contained", "commission_notified": True},
        format="json",
    ).json()
    assert contained["contained_at"] and contained["commission_notified_at"]
    sent = super_admin_client.post(
        f"/api/v1/admin/incidents/{incident_id}/notify",
        {"message": "Some customer numbers were exposed on 4 Dec. Nothing else."},
        format="json",
    )
    assert sent.json() == {"owners_notified": 1}
    assert OutboxMessage.objects.filter(recipient=hotspot.owner.phone).exists()
    closed = super_admin_client.patch(
        f"/api/v1/admin/incidents/{incident_id}", {"status": "closed"}, format="json"
    ).json()
    assert closed["closed_at"]
    assert AuditLog.objects.filter(action__startswith="incident.").count() == 4


def test_owner_sees_only_incidents_they_were_told_about(super_admin_client, hotspot, api):
    incident_id = _incident(super_admin_client, hotspot.business).json()["id"]
    login(api, hotspot.owner)
    url = f"/api/v1/businesses/{hotspot.business.id}/incidents"
    assert api.get(url).json() == []
    super_admin_client.post(
        f"/api/v1/admin/incidents/{incident_id}/notify", {"message": "x"}, format="json"
    )
    assert [i["id"] for i in api.get(url).json()] == [incident_id]


def test_incidents_are_admin_only(api, hotspot):
    login(api, hotspot.owner, mfa=True)
    assert _incident(api, hotspot.business).status_code == 403


def test_sent_sms_are_counted_per_business_and_month(
    django_capture_on_commit_callbacks, hotspot, api
):
    with django_capture_on_commit_callbacks(execute=True):
        for i in range(3):
            outbox.queue_message(
                channel="sms",
                recipient="+255754000111",
                body="hi",
                idempotency_key=f"t:{i}",
                business=hotspot.business,
            )
        outbox.queue_message(channel="email", recipient="a@b.co", body="x", idempotency_key="e")
    assert len(LocMemBackend.sent) == 4
    assert SmsUsage.objects.get(business=hotspot.business).sent == 3
    login(api, hotspot.owner)
    months = api.get(f"/api/v1/businesses/{hotspot.business.id}/sms-usage").json()["months"]
    assert months == [{"month": timezone.localdate().isoformat()[:7], "sent": 3}]
