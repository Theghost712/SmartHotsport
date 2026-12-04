"""Read-only views of payments for other modules (customers export and deletion)."""

from .models import Payment


def purchases_for_customer(customer) -> list[dict]:
    return [
        {
            "reference": p.reference,
            "amount_tzs": p.amount_tzs,
            "status": p.status,
            "package": p.package.name,
            "location": p.location.name,
            "created_at": p.created_at.isoformat(),
        }
        for p in Payment.objects.for_business(customer.business_id)
        .filter(customer=customer)
        .select_related("package", "location")
        .order_by("created_at")
    ]


def forget_customer_numbers(customer) -> int:
    """Remove the phone number from the customer's payments; amounts stay (FR-170)."""
    return (
        Payment.objects.for_business(customer.business_id)
        .filter(customer=customer)
        .update(msisdn="deleted")
    )
