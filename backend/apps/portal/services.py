"""Portal checks: is this code usable here, and what is left on it (FR-145, FR-153)."""

from dataclasses import dataclass

from django.conf import settings
from django.db import connection
from django.utils import timezone

from apps.core import ratelimit
from apps.locations.models import Location
from apps.tenancy.models import Business
from apps.vouchers.models import Voucher
from apps.vouchers.services import normalize_code, remaining

FAILURE_LIMIT = 5
FAILURE_WINDOW_SECONDS = 15 * 60

_STATUS_REASONS = {
    Voucher.Status.USED: "used",
    Voucher.Status.EXPIRED: "expired",
    Voucher.Status.SUSPENDED: "suspended",
    Voucher.Status.REFUNDED: "refunded",
    Voucher.Status.CANCELLED: "cancelled",
    Voucher.Status.RESERVED: "unknown",
}


@dataclass
class CheckResult:
    valid: bool
    reason: str = ""
    voucher: Voucher | None = None
    remaining: dict | None = None


def device_identity(mac: str, ip: str) -> str:
    """Who is trying: the phone's MAC address when the router gave it, else its IP."""
    return (mac or "").upper().strip() or ip or "unknown"


def is_locked(identity: str) -> bool:
    return ratelimit.is_limited("portal-voucher", identity, FAILURE_LIMIT)


def _record_failure(identity: str) -> None:
    ratelimit.increment("portal-voucher", identity, FAILURE_WINDOW_SECONDS)


def usable_at_location(code: str, location: Location) -> bool:
    """The same decision RADIUS will make, at any router of this location."""
    with connection.cursor() as cursor:
        cursor.execute(
            """
            SELECT 1 FROM radius_usable u
            JOIN network_devices d ON d.id = u.device_id
            WHERE u.username = %s AND d.location_id = %s
            LIMIT 1
            """,
            [code, location.pk],
        )
        return cursor.fetchone() is not None


def _reason(voucher: Voucher, location: Location) -> str:
    if voucher.status in _STATUS_REASONS:
        return _STATUS_REASONS[voucher.status]
    now = timezone.now()
    if voucher.expires_at and voucher.expires_at <= now:
        return "expired"
    if (
        voucher.first_login_at is None
        and voucher.activation_deadline_at
        and voucher.activation_deadline_at <= now
    ):
        return "expired"
    left = remaining(voucher)
    if left["seconds_left"] <= 0 or (left["bytes_left"] is not None and left["bytes_left"] <= 0):
        return "used"
    if not voucher.package.offers.filter(location=location).exists():
        return "not_offered_here"
    return "unavailable"


def check_voucher(*, raw_code: str, location: Location, mac: str = "", ip: str = "") -> CheckResult:
    identity = device_identity(mac, ip)
    if is_locked(identity):
        return CheckResult(valid=False, reason="locked")
    business = location.business
    from apps.customers.services import is_device_blocked

    if mac and is_device_blocked(business.pk, mac):
        return CheckResult(valid=False, reason="blocked")
    if business.status != Business.Status.ACTIVE or location.status != Location.Status.ACTIVE:
        return CheckResult(valid=False, reason="unavailable")
    code = normalize_code(raw_code)
    voucher = (
        Voucher.objects.for_business(business).select_related("package").filter(code=code).first()
        if 8 <= len(code) <= 12
        else None
    )
    if voucher is None:
        _record_failure(identity)
        return CheckResult(valid=False, reason="unknown")
    if usable_at_location(code, location):
        return CheckResult(valid=True, voucher=voucher, remaining=remaining(voucher))
    reason = _reason(voucher, location)
    _record_failure(identity)
    return CheckResult(valid=False, reason=reason, voucher=voucher)


def balance(*, raw_code: str, location: Location, ip: str) -> CheckResult:
    """Time and data left on a code (FR-153). Limited per IP address."""
    if ratelimit.increment("portal-balance", ip or "unknown", 10 * 60) > 30:
        return CheckResult(valid=False, reason="locked")
    code = normalize_code(raw_code)
    voucher = (
        Voucher.objects.for_business(location.business_id)
        .select_related("package")
        .filter(code=code)
        .first()
    )
    if voucher is None:
        return CheckResult(valid=False, reason="unknown")
    if voucher.status in _STATUS_REASONS:
        return CheckResult(valid=False, reason=_STATUS_REASONS[voucher.status], voucher=voucher)
    return CheckResult(valid=True, voucher=voucher, remaining=remaining(voucher))


def selling_enabled(business) -> bool:
    """Whether the portal may sell online (FR-156, FR-129). Payments decide in phase 4."""
    try:
        from apps.payments.services import can_sell_online
    except ImportError:
        return False
    return can_sell_online(business)


def portal_url(location) -> str:
    return f"{settings.PORTAL_BASE_URL}/p/{location.pk}/"
