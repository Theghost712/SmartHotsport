"""Record incidents, change their state and tell affected businesses (FR-172)."""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.notifications.services import notice, queue_message
from apps.tenancy.models import BusinessMember

from .models import SecurityIncident

FIELDS = ("title", "description", "severity", "personal_data_involved", "detected_at")


def get_incident(incident_id) -> SecurityIncident:
    incident = SecurityIncident.objects.filter(pk=incident_id).first()
    if incident is None:
        raise ServiceError("not_found", "Incident not found.", status_code=404)
    return incident


@transaction.atomic
def record(*, actor, data: dict, business_ids, request=None) -> SecurityIncident:
    incident = SecurityIncident.objects.create(
        recorded_by=actor, **{k: data[k] for k in FIELDS if k in data}
    )
    incident.businesses.set(business_ids)
    audit.record(
        "incident.recorded",
        actor=actor,
        obj=incident,
        request=request,
        details={"severity": incident.severity, "businesses": len(business_ids)},
    )
    return incident


@transaction.atomic
def update(*, actor, incident: SecurityIncident, data: dict, request=None) -> SecurityIncident:
    now = timezone.now()
    status = data.get("status")
    if status == "contained" and not incident.contained_at:
        incident.contained_at = now
    if status == "closed":
        incident.closed_at = incident.closed_at or now
        incident.contained_at = incident.contained_at or now
    if data.get("commission_notified") and not incident.commission_notified_at:
        incident.commission_notified_at = now
    for key in ("title", "description", "severity", "status", "personal_data_involved"):
        if key in data:
            setattr(incident, key, data[key])
    incident.save()
    if "business_ids" in data:
        incident.businesses.set(data["business_ids"])
    audit.record(
        "incident.updated",
        actor=actor,
        obj=incident,
        request=request,
        details={k: str(v) for k, v in data.items() if k != "description"},
    )
    return incident


@transaction.atomic
def notify_businesses(*, actor, incident: SecurityIncident, message: str, request=None) -> int:
    """SMS (and email where known) to every owner of every affected business."""
    sent = 0
    round_id = int(timezone.now().timestamp())
    for business in incident.businesses.all():
        notice(
            business,
            code="security_incident",
            text=f"Security notice: {message}",
            level="danger",
        )
        owners = (
            BusinessMember.objects.for_business(business)
            .filter(role=BusinessMember.Role.OWNER, user__is_active=True)
            .select_related("user")
        )
        for member in owners:
            text = f"SmartHotspot security notice for {business.name}: {message}"
            queue_message(
                channel="sms",
                recipient=member.user.phone,
                body=text[:480],
                idempotency_key=f"incident:{incident.pk}:{round_id}:sms:{member.pk}",
                business=business,
            )
            if member.user.email:
                queue_message(
                    channel="email",
                    recipient=member.user.email,
                    body=(
                        f"{text}\n\nIncident: {incident.title}\n"
                        f"Detected: {incident.detected_at:%Y-%m-%d %H:%M}"
                    ),
                    idempotency_key=f"incident:{incident.pk}:{round_id}:email:{member.pk}",
                    business=business,
                )
            sent += 1
    incident.businesses_notified_at = timezone.now()
    incident.save(update_fields=["businesses_notified_at", "updated_at"])
    audit.record(
        "incident.businesses_notified",
        actor=actor,
        obj=incident,
        request=request,
        details={"owners": sent},
    )
    return sent
