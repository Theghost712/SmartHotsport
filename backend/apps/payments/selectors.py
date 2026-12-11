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


def usage_for_customer(customer) -> dict:
    """Sessions, time and data used on the vouchers this customer bought (FR-098)."""
    from django.db.models import Count, Sum

    from apps.radius.models import Radacct

    voucher_ids = (
        Payment.objects.for_business(customer.business_id)
        .filter(customer=customer, voucher__isnull=False)
        .values_list("voucher_id", flat=True)
    )
    totals = Radacct.objects.filter(
        business_id=customer.business_id, voucher_id__in=list(voucher_ids)
    ).aggregate(
        sessions=Count("radacctid"),
        seconds=Sum("acctsessiontime"),
        upload=Sum("acctinputoctets"),
        download=Sum("acctoutputoctets"),
    )
    return {
        "sessions": totals["sessions"] or 0,
        "seconds": totals["seconds"] or 0,
        "upload_bytes": totals["upload"] or 0,
        "download_bytes": totals["download"] or 0,
    }
