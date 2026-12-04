"""Business registration, approval and membership (SRS 3.2, use case 6.1)."""

import logging
import secrets

from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.text import slugify
from rest_framework import status

from apps.accounts.models import User
from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.core.phone import normalize_phone
from apps.notifications import services as notifications

from .models import Business, BusinessMember

logger = logging.getLogger(__name__)

Status = Business.Status
Role = BusinessMember.Role

# Allowed status changes. Deactivated is final.
_TRANSITIONS = {
    "approve": ({Status.PENDING}, Status.ACTIVE),
    "suspend": ({Status.PENDING, Status.ACTIVE}, Status.SUSPENDED),
    "reactivate": ({Status.SUSPENDED}, Status.ACTIVE),
    "deactivate": ({Status.PENDING, Status.ACTIVE, Status.SUSPENDED}, Status.DEACTIVATED),
}

_AUDIT_ACTIONS = {
    "approve": "business.approved",
    "suspend": "business.suspended",
    "reactivate": "business.reactivated",
    "deactivate": "business.deactivated",
}

_EDITABLE_FIELDS = {
    "name",
    "phone",
    "email",
    "tcra_licence_no",
    "tcra_licence_type",
    "tcra_licence_expiry",
    "portal_color",
}


def _unique_slug(name: str) -> str:
    base = slugify(name)[:60] or "business"
    if not Business.objects.filter(slug=base).exists():
        return base
    return f"{base}-{secrets.token_hex(3)}"


def register_business(*, user: User, data: dict, request=None) -> Business:
    """Create a pending business owned by ``user`` and tell the platform admins."""
    if user.phone_verified_at is None:
        raise ServiceError(
            "phone_not_verified",
            "Verify your phone number before registering a business.",
            status_code=status.HTTP_403_FORBIDDEN,
        )
    if not data.get("accept_dpa"):
        raise ServiceError("dpa_not_accepted", "Accept the data processing agreement to continue.")
    fields = {key: data[key] for key in _EDITABLE_FIELDS if key in data}
    fields["phone"] = normalize_phone(fields.get("phone") or user.phone)

    for _ in range(3):
        try:
            with transaction.atomic():
                business = Business.objects.create(
                    **fields,
                    slug=_unique_slug(fields["name"]),
                    status=Status.PENDING,
                    dpa_accepted_at=timezone.now(),
                )
                BusinessMember.objects.create(business=business, user=user, role=Role.OWNER)
                audit.record(
                    "business.registered",
                    actor=user,
                    business=business,
                    obj=business,
                    request=request,
                )
                for admin in User.objects.filter(
                    platform_role=User.PlatformRole.SUPER_ADMIN, is_active=True
                ):
                    notifications.queue_message(
                        channel="sms",
                        recipient=admin.phone,
                        body=f"SmartHotspot: biashara mpya '{business.name}' inasubiri idhini.",
                        idempotency_key=f"business-registered:{business.id}:{admin.id}",
                    )
            return business
        except IntegrityError:
            # Slug collision with a concurrent registration; pick another slug.
            logger.warning("business_slug_collision", extra={"name": fields["name"]})
    raise ServiceError("conflict", "Could not register the business. Try again.", status_code=409)


def update_business(*, actor: User, business: Business, data: dict, request=None) -> Business:
    changes = {key: value for key, value in data.items() if key in _EDITABLE_FIELDS}
    if "phone" in changes:
        changes["phone"] = normalize_phone(changes["phone"])
    with transaction.atomic():
        locked = Business.objects.select_for_update().get(pk=business.pk)
        before = {key: str(getattr(locked, key)) for key in changes}
        for key, value in changes.items():
            setattr(locked, key, value)
        locked.save(update_fields=[*changes.keys(), "updated_at"])
        audit.record(
            "business.updated",
            actor=actor,
            business=locked,
            obj=locked,
            request=request,
            details={"before": before, "after": {k: str(v) for k, v in changes.items()}},
        )
    return locked


def change_status(
    *, actor: User, business_id, action: str, reason: str = "", request=None
) -> Business:
    """Apply an admin status change. Repeating a change that already happened is a no-op."""
    allowed_from, target = _TRANSITIONS[action]
    with transaction.atomic():
        business = Business.objects.select_for_update().filter(pk=business_id).first()
        if business is None:
            raise ServiceError("not_found", "Business not found.", status_code=404)
        if business.status == target:
            return business
        if business.status not in allowed_from:
            raise ServiceError(
                "invalid_transition",
                f"A {business.status} business cannot be changed with '{action}'.",
                status_code=409,
                details={"status": business.status, "action": action},
            )
        previous = business.status
        business.status = target
        business.status_reason = reason
        update_fields = ["status", "status_reason", "updated_at"]
        if action == "approve":
            business.approved_at = timezone.now()
            business.approved_by = actor
            update_fields += ["approved_at", "approved_by"]
        business.save(update_fields=update_fields)
        audit.record(
            _AUDIT_ACTIONS[action],
            actor=actor,
            business=business,
            obj=business,
            request=request,
            details={"from": previous, "to": target, "reason": reason},
        )
        if action == "approve":
            for member in (
                BusinessMember.objects.for_business(business)
                .filter(role=Role.OWNER)
                .select_related("user")
            ):
                notifications.queue_message(
                    channel="sms",
                    recipient=member.user.phone,
                    body=f"SmartHotspot: biashara '{business.name}' imeidhinishwa. Karibu!",
                    idempotency_key=f"business-approved:{business.id}:{member.user_id}",
                    business=business,
                )
    return business


# --- Members -------------------------------------------------------------------


def add_member(*, actor: User, business: Business, phone: str, role: str, request=None):
    phone = normalize_phone(phone)
    user = User.objects.filter(phone=phone, is_active=True).first()
    if user is None:
        raise ServiceError(
            "user_not_found",
            "No SmartHotspot account uses this phone number. Ask them to register first.",
            status_code=404,
        )
    try:
        with transaction.atomic():
            member = BusinessMember.objects.create(business=business, user=user, role=role)
            audit.record(
                "member.added",
                actor=actor,
                business=business,
                obj=member,
                request=request,
                details={"user_id": str(user.id), "role": role},
            )
    except IntegrityError as exc:
        raise ServiceError(
            "member_exists", "This person is already a member.", status_code=409
        ) from exc
    return member


def _lock_members(business: Business) -> list[BusinessMember]:
    """Lock every member row of the business so owner counts cannot race."""
    return list(BusinessMember.objects.for_business(business).select_for_update().order_by("id"))


def _get_member(members: list[BusinessMember], member_id) -> BusinessMember:
    for member in members:
        if str(member.id) == str(member_id):
            return member
    raise ServiceError("not_found", "Member not found.", status_code=404)


def _guard_last_owner(members: list[BusinessMember], member: BusinessMember) -> None:
    owners = [m for m in members if m.role == Role.OWNER]
    if member.role == Role.OWNER and len(owners) == 1:
        raise ServiceError(
            "last_owner",
            "A business must keep at least one owner. Add another owner first.",
            status_code=409,
        )


def change_member_role(*, actor: User, business: Business, member_id, role: str, request=None):
    with transaction.atomic():
        members = _lock_members(business)
        member = _get_member(members, member_id)
        if member.role == role:
            return member
        if role != Role.OWNER:
            _guard_last_owner(members, member)
        previous = member.role
        member.role = role
        member.save(update_fields=["role", "updated_at"])
        audit.record(
            "member.role_changed",
            actor=actor,
            business=business,
            obj=member,
            request=request,
            details={"from": previous, "to": role},
        )
    return member


def remove_member(*, actor: User, business: Business, member_id, request=None) -> None:
    with transaction.atomic():
        members = _lock_members(business)
        member = _get_member(members, member_id)
        _guard_last_owner(members, member)
        audit.record(
            "member.removed",
            actor=actor,
            business=business,
            obj=member,
            request=request,
            details={"user_id": str(member.user_id), "role": member.role},
        )
        member.delete()
