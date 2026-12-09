"""Online purchases: merchant account, start, confirmation, expiry, activation (SDD 7.1 to 7.3).

``confirm`` and ``apply_success`` are the one place a sale happens. Whatever learns
that money arrived (callback, portal poll, reconciliation) goes through them, and they
lock the payment row and do nothing if it is already final, so a sale is recorded
once however many times it is reported (SDD 11.2).
"""

import hashlib
import hmac
import json
import logging
import secrets
from datetime import timedelta

from django.conf import settings
from django.core.cache import cache
from django.db import IntegrityError, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.catalog.models import Package
from apps.core import crypto, ratelimit
from apps.core.exceptions import ServiceError
from apps.core.phone import mask_phone, normalize_phone
from apps.customers import services as customers
from apps.devices.drivers import Capability, DriverError, get_driver
from apps.devices.models import NetworkDevice
from apps.ledger import services as ledger
from apps.locations.models import Location
from apps.notifications.services import notice, queue_message
from apps.radius.models import Radacct
from apps.tenancy.models import Business
from apps.vouchers.models import Voucher
from apps.vouchers.services import format_code, new_vouchers

from .models import (
    FINAL_WITH_VOUCHER,
    ActivationJob,
    MerchantAccount,
    Payment,
    PaymentEvent,
)
from .providers import ProviderError, ProviderStatus, SignatureError, available, get_provider
from .providers.base import redact

logger = logging.getLogger(__name__)

REFERENCE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
OPEN_STATUSES = [Payment.Status.INITIATED, Payment.Status.PENDING]
POLL_QUERY_AFTER_SECONDS = 20
POLL_QUERY_EVERY_SECONDS = 10


# --- merchant account (FR-156) ------------------------------------------------


def get_merchant(business) -> MerchantAccount | None:
    return MerchantAccount.objects.for_business(business).first()


def merchant_credentials(merchant: MerchantAccount) -> dict:
    """Decrypted credentials, for adapters that need them. Never logged."""
    return json.loads(crypto.decrypt(merchant.credentials_enc, context=f"merchant:{merchant.pk}"))


@transaction.atomic
def save_merchant(
    *, actor, business, provider: str, external_merchant_id: str, credentials: dict, request=None
) -> MerchantAccount:
    if provider not in available():
        raise ServiceError("unknown_provider", "That payment provider is not available.")
    merchant = MerchantAccount.objects.for_business(
        business
    ).select_for_update().first() or MerchantAccount(business=business)
    merchant.provider = provider
    merchant.external_merchant_id = external_merchant_id.strip()
    merchant.credentials_enc = crypto.encrypt(
        json.dumps(credentials, sort_keys=True), context=f"merchant:{merchant.pk}"
    )
    merchant.status = MerchantAccount.Status.PENDING
    merchant.verified_at = None
    merchant.last_error = ""
    merchant.save()
    audit.record(
        "merchant_account.updated",
        actor=actor,
        business=business,
        obj=merchant,
        request=request,
        details={"provider": provider, "external_merchant_id": merchant.external_merchant_id},
    )
    return merchant


def verify_merchant(*, actor, business, request=None) -> MerchantAccount:
    """Check the credentials with the aggregator before the portal may sell (FR-156)."""
    merchant = get_merchant(business)
    if merchant is None:
        raise ServiceError("not_found", "Add the merchant account first.", status_code=404)
    try:
        get_provider(merchant.provider).verify_merchant(merchant=merchant)
    except ProviderError as exc:
        merchant.status = MerchantAccount.Status.PENDING
        merchant.last_error = str(exc)[:255]
        merchant.save(update_fields=["status", "last_error", "updated_at"])
        audit.record(
            "merchant_account.verification_failed",
            actor=actor,
            business=business,
            obj=merchant,
            request=request,
        )
        raise ServiceError(
            "merchant_not_verified",
            "The aggregator did not accept these details. Check them and try again.",
            status_code=409,
            details={"provider_message": merchant.last_error},
        ) from exc
    merchant.status = MerchantAccount.Status.VERIFIED
    merchant.verified_at = timezone.now()
    merchant.last_error = ""
    merchant.save(update_fields=["status", "verified_at", "last_error", "updated_at"])
    audit.record(
        "merchant_account.verified", actor=actor, business=business, obj=merchant, request=request
    )
    return merchant


def can_sell_online(business) -> bool:
    """The portal offers mobile money only with an active business and verified account."""
    if business.status != Business.Status.ACTIVE:
        return False
    merchant = get_merchant(business)
    if merchant is None or merchant.status != MerchantAccount.Status.VERIFIED:
        return False
    if merchant.provider not in available():
        return False
    try:
        from apps.subscriptions.services import allows_online_sales
    except ImportError:
        return True
    return allows_online_sales(business)


# --- starting a purchase (SDD 7.1 steps 1-2) ------------------------------------


def _new_reference() -> str:
    return "SH" + "".join(secrets.choice(REFERENCE_ALPHABET) for _ in range(10))


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _event(payment, kind, *, provider=None, outcome="", payload=None, **fields) -> None:
    PaymentEvent.objects.create(
        business_id=payment.business_id if payment else None,
        payment=payment,
        provider=provider or (payment.provider if payment else ""),
        kind=kind,
        outcome=outcome[:40],
        payload=redact(payload or {}),
        reference=(payment.reference if payment else fields.pop("reference", ""))[:40],
        **fields,
    )


def _limit(scope: str, identity: str) -> None:
    if ratelimit.increment(scope, identity, 10 * 60) > settings.PAYMENT_START_LIMIT:
        raise ServiceError(
            "rate_limited",
            "Too many payment attempts. Please wait a few minutes.",
            status_code=429,
        )


def start_payment(
    *, location: Location, package_id, raw_msisdn: str, mac: str, ip: str, consent: bool
) -> tuple[Payment, str]:
    """Create the payment, then ask the aggregator to prompt the customer's phone."""
    business = location.business
    if not consent:
        raise ServiceError(
            "consent_required", "Please accept the terms and privacy notice to continue."
        )
    if location.status != Location.Status.ACTIVE or not can_sell_online(business):
        raise ServiceError(
            "selling_unavailable",
            "Mobile money is not available here. Please buy a voucher from the attendant.",
            status_code=409,
        )
    package = (
        Package.objects.for_business(business)
        .filter(pk=package_id, status=Package.Status.ACTIVE, offers__location=location)
        .first()
    )
    if package is None:
        raise ServiceError("package_unavailable", "That package is not sold here.", status_code=404)
    msisdn = normalize_phone(raw_msisdn)
    from apps.portal.services import device_identity

    _limit("portal-pay-device", device_identity(mac, ip))
    _limit("portal-pay-number", msisdn)
    if customers.is_blocked(business.pk, msisdn) or (
        mac and customers.is_device_blocked(business.pk, mac)
    ):
        raise ServiceError(
            "customer_blocked",
            "This number cannot buy here. Please see the attendant.",
            status_code=403,
        )
    merchant = get_merchant(business)
    token = secrets.token_urlsafe(24)
    now = timezone.now()
    with transaction.atomic():
        customer = customers.find_or_create(business.pk, msisdn)
        customers.record_consent(customer)
        for attempt in range(3):
            try:
                with transaction.atomic():
                    payment = Payment.objects.create(
                        business=business,
                        reference=_new_reference(),
                        provider=merchant.provider,
                        msisdn=msisdn,
                        customer=customer,
                        amount_tzs=package.price_tzs,
                        package=package,
                        location=location,
                        client_mac=(mac or "").upper()[:17],
                        client_ip=ip or None,
                        portal_token_hash=token_hash(token),
                        expires_at=now + timedelta(seconds=settings.PAYMENT_TIMEOUT_SECONDS),
                    )
                break
            except IntegrityError:
                if attempt == 2:
                    raise
    provider = get_provider(merchant.provider)
    try:
        result = provider.start_payment(
            merchant=merchant,
            reference=payment.reference,
            msisdn=msisdn,
            amount_tzs=payment.amount_tzs,
            description=f"{business.name}: {package.name}"[:60],
        )
    except ProviderError as exc:
        Payment.all_objects.filter(pk=payment.pk, status=Payment.Status.INITIATED).update(
            status=Payment.Status.FAILED,
            failure_reason="provider_unavailable",
            updated_at=timezone.now(),
        )
        _event(payment, PaymentEvent.Kind.START, outcome="error", payload={"error": str(exc)})
        logger.warning("payment start failed", extra={"reference": payment.reference})
        raise ServiceError(
            "provider_unavailable",
            "Mobile money is not available right now. Try again, or buy a voucher from the "
            "attendant.",
            status_code=503,
        ) from exc
    Payment.all_objects.filter(pk=payment.pk, status=Payment.Status.INITIATED).update(
        status=Payment.Status.PENDING,
        provider_ref=result.provider_ref[:120],
        updated_at=timezone.now(),
    )
    _event(payment, PaymentEvent.Kind.START, outcome="accepted", payload=result.raw)
    logger.info(
        "payment started",
        extra={"reference": payment.reference, "msisdn": mask_phone(msisdn)},
    )
    payment.refresh_from_db()
    return payment, token


def payment_for_portal(reference: str, token: str) -> Payment | None:
    """The payment the portal is waiting for, only with its own token (SDD 8.3)."""
    payment = (
        Payment.all_objects.select_related("voucher", "business")
        .filter(reference=reference)
        .first()
    )
    if payment is None or not hmac.compare_digest(payment.portal_token_hash, token_hash(token)):
        return None
    age = (timezone.now() - payment.created_at).total_seconds()
    if (
        payment.status == Payment.Status.PENDING
        and age > POLL_QUERY_AFTER_SECONDS
        and cache.add(f"pay-poll:{payment.pk}", 1, POLL_QUERY_EVERY_SECONDS)
    ):
        # The callback may be late or lost; ask the aggregator ourselves (FR-076).
        payment = confirm(payment, source="poll")
        payment = Payment.all_objects.select_related("voucher").get(pk=payment.pk)
    return payment


# --- confirmation: the one place a sale happens (SDD 7.1 step 4) ------------------


def confirm(payment: Payment, *, source: str) -> Payment:
    """Ask the aggregator for the payment's status and record the answer."""
    if payment.status in FINAL_WITH_VOUCHER:
        return payment
    merchant = get_merchant(payment.business_id)
    try:
        result = get_provider(payment.provider).query_status(
            merchant=merchant, reference=payment.reference
        )
    except ProviderError as exc:
        _event(
            payment,
            PaymentEvent.Kind.STATUS_QUERY,
            outcome="error",
            payload={"error": str(exc), "source": source},
        )
        return payment
    _event(
        payment,
        PaymentEvent.Kind.STATUS_QUERY,
        outcome=result.status,
        payload={**result.raw, "source": source},
    )
    if result.status == ProviderStatus.SUCCESSFUL:
        return apply_success(
            payment.pk,
            source=source,
            amount_tzs=result.amount_tzs,
            provider_ref=result.provider_ref,
        )
    if result.status == ProviderStatus.FAILED:
        return apply_failure(payment.pk, reason="declined")
    return payment


def _sms_code(payment: Payment, voucher: Voucher) -> str:
    code = format_code(voucher.code)
    name = voucher.terms.get("package_name", "")
    return (
        f"{payment.business.name}: Vocha yako ni {code} ({name}). Ingia kwenye WiFi kwa namba "
        f"hii. Your voucher code is {code}. Ref {payment.reference}"
    )


def apply_success(
    payment_id, *, source: str, amount_tzs: int | None, provider_ref: str = ""
) -> Payment:
    """Payment Successful, voucher Sold, ledger sale, SMS and activation, all or nothing."""
    with transaction.atomic():
        payment = (
            Payment.all_objects.select_for_update()
            .select_related("business", "package")
            .get(pk=payment_id)
        )
        if payment.status in FINAL_WITH_VOUCHER:
            return payment
        if amount_tzs is not None and amount_tzs != payment.amount_tzs:
            payment.needs_review = True
            payment.review_note = (
                f"Aggregator amount {amount_tzs} differs from {payment.amount_tzs}"
            )
            payment.save(update_fields=["needs_review", "review_note", "updated_at"])
            logger.error("payment amount mismatch", extra={"reference": payment.reference})
            notice(
                payment.business,
                code="payment_review",
                text=f"Payment {payment.reference}: the aggregator reported a different amount",
                level="warning",
                link="payments?needs_review=1",
            )
            return payment
        was_waiting = payment.status in OPEN_STATUSES
        now = timezone.now()
        (voucher,) = new_vouchers(
            business=payment.business,
            package=payment.package,
            count=1,
            status=Voucher.Status.SOLD,
            channel=Voucher.Channel.ONLINE,
            sold_at=now,
            reason="paid",
        )
        payment.status = Payment.Status.SUCCESSFUL
        payment.voucher = voucher
        payment.confirmed_at = now
        payment.confirmed_by = source[:16]
        if provider_ref and not payment.provider_ref:
            payment.provider_ref = provider_ref[:120]
        payment.save()
        ledger.post_sale(
            voucher=voucher, amount_tzs=payment.amount_tzs, channel="online", payment=payment
        )
        if payment.customer_id:
            payment.customer.last_purchase_at = now
            payment.customer.save(update_fields=["last_purchase_at", "updated_at"])
        queue_message(
            channel="sms",
            recipient=payment.msisdn,
            body=_sms_code(payment, voucher),
            idempotency_key=f"sms:payment:{payment.pk}",
            business=payment.business,
        )
        if was_waiting and (payment.client_mac or payment.client_ip):
            ActivationJob.objects.create(
                business=payment.business,
                payment=payment,
                next_attempt_at=now + timedelta(seconds=settings.ACTIVATION_FIRST_CHECK_SECONDS),
                give_up_at=now
                + timedelta(
                    seconds=settings.ACTIVATION_FIRST_CHECK_SECONDS
                    + settings.ACTIVATION_GIVE_UP_SECONDS
                ),
            )
    logger.info("payment successful", extra={"reference": payment.reference, "source": source})
    return payment


def apply_failure(payment_id, *, reason: str) -> Payment:
    with transaction.atomic():
        payment = (
            Payment.all_objects.select_for_update().select_related("business").get(pk=payment_id)
        )
        if payment.status in OPEN_STATUSES:
            payment.status = Payment.Status.FAILED
            payment.failure_reason = reason[:200]
            payment.save(update_fields=["status", "failure_reason", "updated_at"])
            # FR-120: tell the customer nothing was charged.
            queue_message(
                channel="sms",
                recipient=payment.msisdn,
                body=(
                    f"{payment.business.name}: Malipo {payment.reference} hayakukamilika, "
                    "hujakatwa pesa. The payment did not go through; you were not charged."
                ),
                idempotency_key=f"sms:payment-failed:{payment.pk}",
                business=payment.business,
            )
    return payment


# --- payment callbacks (SDD 8.4) -------------------------------------------------


def handle_callback(provider_name: str, *, headers, body: bytes, params=None) -> str:
    """Verify, store and act on one callback. Returns what happened, for the response.

    ``params`` are the webhook URL's parameters, such as the per-business token that
    providers without signed callbacks put in the callback URL (docs/adr/0002).
    """
    provider = get_provider(provider_name)
    try:
        event = provider.verify_callback(headers=headers, body=body, params=params or {})
    except SignatureError as exc:
        PaymentEvent.objects.create(
            provider=provider_name,
            kind=PaymentEvent.Kind.CALLBACK,
            signature_ok=False,
            outcome="rejected",
            payload={"error": str(exc)[:200]},
        )
        logger.warning("payment callback rejected", extra={"provider": provider_name})
        return "rejected"
    payment = (
        Payment.all_objects.select_related("business").filter(reference=event.reference).first()
    )
    if payment is not None and payment.provider != provider_name:
        payment = None
    outcome = "received" if payment else "unknown_reference"
    try:
        with transaction.atomic():
            PaymentEvent.objects.create(
                business_id=payment.business_id if payment else None,
                payment=payment,
                provider=provider_name,
                kind=PaymentEvent.Kind.CALLBACK,
                event_id=event.event_id[:120],
                reference=event.reference[:40],
                signature_ok=True,
                outcome=outcome,
                payload=redact(event.raw),
            )
    except IntegrityError:
        return "duplicate"
    if payment is None:
        # Stored for review and answered 200 so the aggregator stops retrying (SDD 8.4).
        logger.error("payment callback for unknown reference", extra={"provider": provider_name})
        return "unknown_reference"
    confirm(payment, source="callback")
    return "processed"


# --- jobs (SDD 11.1) --------------------------------------------------------------


def expire_pending() -> int:
    """Payments still waiting after 5 minutes become Expired (SDD 7.3)."""
    due = list(
        Payment.all_objects.filter(
            status__in=OPEN_STATUSES, expires_at__lte=timezone.now()
        ).values_list("pk", flat=True)[:1000]
    )
    expired = 0
    for payment_id in due:
        with transaction.atomic():
            payment = (
                Payment.all_objects.select_for_update(skip_locked=True)
                .filter(pk=payment_id, status__in=OPEN_STATUSES)
                .first()
            )
            if payment is None:
                continue
            payment.status = Payment.Status.EXPIRED
            payment.save(update_fields=["status", "updated_at"])
            expired += 1
    return expired


def _has_open_session(voucher_id) -> bool:
    return Radacct.objects.filter(voucher_id=voucher_id, acctstoptime__isnull=True).exists()


def _router_login(payment: Payment) -> str:
    """Log the buyer's phone in through a router at the location. Returns an error or ''."""
    devices = NetworkDevice.objects.for_business(payment.business_id).filter(
        location_id=payment.location_id, status=NetworkDevice.Status.ONLINE
    )
    if payment.device_id:
        devices = devices.filter(pk=payment.device_id)
    errors = []
    for device in devices:
        driver = get_driver(device)
        if Capability.LOGIN_CLIENT not in driver.capabilities:
            continue
        try:
            driver.login_client(
                device,
                code=payment.voucher.code,
                mac_address=payment.client_mac,
                ip_address=str(payment.client_ip or ""),
            )
            return ""
        except DriverError as exc:
            errors.append(f"{device.name}: {exc}")
    return "; ".join(errors)[:255] or "no router online at this location"


def _run_activation(job_id) -> str:
    now = timezone.now()
    with transaction.atomic():
        job = (
            ActivationJob.all_objects.select_for_update(skip_locked=True, of=("self",))
            .select_related("payment__voucher")
            .filter(pk=job_id, status=ActivationJob.Status.PENDING, next_attempt_at__lte=now)
            .first()
        )
        if job is None:
            return "skipped"
        if _has_open_session(job.payment.voucher_id):
            job.status = ActivationJob.Status.SUCCEEDED
            job.save(update_fields=["status", "updated_at"])
            return "succeeded"
        if now >= job.give_up_at:
            job.status = ActivationJob.Status.GAVE_UP
            job.save(update_fields=["status", "updated_at"])
            logger.warning("activation gave up", extra={"reference": job.payment.reference})
            return "gave_up"
        job.attempts += 1
        job.next_attempt_at = now + timedelta(seconds=settings.ACTIVATION_RETRY_SECONDS)
        job.save(update_fields=["attempts", "next_attempt_at", "updated_at"])
        payment = job.payment
    # The router call runs outside the transaction so no row stays locked meanwhile.
    error = _router_login(payment)
    ActivationJob.all_objects.filter(pk=job_id).update(last_error=error, updated_at=timezone.now())
    return "retry" if error else "login_sent"


def run_activation_jobs(limit: int = 100) -> dict:
    due = ActivationJob.all_objects.filter(
        status=ActivationJob.Status.PENDING, next_attempt_at__lte=timezone.now()
    ).values_list("pk", flat=True)[:limit]
    outcomes: dict[str, int] = {}
    for job_id in list(due):
        outcome = _run_activation(job_id)
        outcomes[outcome] = outcomes.get(outcome, 0) + 1
    return outcomes


def get_payment(business, payment_id) -> Payment:
    payment = (
        Payment.objects.for_business(business)
        .select_related("voucher", "package", "location")
        .filter(pk=payment_id)
        .first()
    )
    if payment is None:
        raise ServiceError("not_found", "Payment not found.", status_code=404)
    return payment
