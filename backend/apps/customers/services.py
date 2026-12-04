"""Find customers by phone, record consent, block, export and delete data (FR-095 to FR-100)."""

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError

from .models import Consent, Customer


def find_or_create(business_id, phone: str) -> Customer:
    """The customer for an E.164 number at a business; creates it on first purchase."""
    customer = Customer.objects.for_business(business_id).filter(phone=phone).first()
    if customer:
        return customer
    try:
        with transaction.atomic():
            return Customer.objects.create(business_id=business_id, phone=phone)
    except IntegrityError:
        return Customer.objects.for_business(business_id).get(phone=phone)


def record_consent(customer: Customer, purpose: str = Consent.Purpose.PURCHASE) -> Consent:
    return Consent.objects.create(
        business_id=customer.business_id,
        customer=customer,
        purpose=purpose,
        policy_version=settings.PRIVACY_POLICY_VERSION,
        given_at=timezone.now(),
    )


def is_blocked(business_id, phone: str) -> bool:
    return (
        Customer.objects.for_business(business_id)
        .filter(phone=phone, blocked_at__isnull=False)
        .exists()
    )


def get_customer(business, customer_id) -> Customer:
    customer = Customer.objects.for_business(business).filter(pk=customer_id).first()
    if customer is None:
        raise ServiceError("not_found", "Customer not found.", status_code=404)
    return customer


def set_blocked(*, actor, customer: Customer, blocked: bool, reason: str = "", request=None):
    """Block or unblock a number from buying at this business (FR-099)."""
    customer.blocked_at = timezone.now() if blocked else None
    customer.block_reason = reason[:200] if blocked else ""
    customer.save(update_fields=["blocked_at", "block_reason", "updated_at"])
    audit.record(
        "customer.blocked" if blocked else "customer.unblocked",
        actor=actor,
        business=customer.business,
        obj=customer,
        request=request,
        details={"reason": reason[:200]} if blocked else None,
    )
    return customer


def personal_data(customer: Customer) -> dict:
    """Everything this module holds about one customer (FR-170)."""
    return {
        "id": str(customer.id),
        "phone": customer.phone,
        "created_at": customer.created_at.isoformat(),
        "blocked_at": customer.blocked_at.isoformat() if customer.blocked_at else None,
        "consents": [
            {
                "purpose": consent.purpose,
                "policy_version": consent.policy_version,
                "given_at": consent.given_at.isoformat(),
            }
            for consent in customer.consents.all()
        ],
    }


def record_export(*, actor, customer: Customer, request=None) -> None:
    audit.record(
        "customer.data_exported",
        actor=actor,
        business=customer.business,
        obj=customer,
        request=request,
    )


@transaction.atomic
def delete_personal_data(*, actor, customer: Customer, request=None) -> Customer:
    """Remove the phone number; sales records stay, without it (FR-170, SRS 4.7)."""
    if customer.data_deleted_at:
        return customer
    customer.phone = None
    customer.data_deleted_at = timezone.now()
    customer.save(update_fields=["phone", "data_deleted_at", "updated_at"])
    audit.record(
        "customer.data_deleted",
        actor=actor,
        business=customer.business,
        obj=customer,
        request=request,
    )
    return customer
