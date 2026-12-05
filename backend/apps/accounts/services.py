"""Account workflows: registration, one-time codes, login, password reset, two-factor."""

import hashlib
import hmac
import logging
import secrets
from datetime import timedelta

import pyotp
from django.conf import settings
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError
from django.db import IntegrityError, transaction
from django.utils import timezone
from rest_framework import status

from apps.audit import services as audit
from apps.core import crypto, ratelimit
from apps.core.exceptions import ServiceError
from apps.core.phone import mask_phone, normalize_phone
from apps.notifications import services as notifications

from .models import OneTimeCode, TotpDevice, User
from .permissions import MFA_SESSION_KEY

logger = logging.getLogger(__name__)

_OTP_SEND_SCOPE = "otp_send"
_LOGIN_ACCOUNT_SCOPE = "login_account"
_LOGIN_IP_SCOPE = "login_ip"


# --- Registration ------------------------------------------------------------


def _check_password(password: str, user: User | None = None) -> None:
    try:
        validate_password(password, user=user)
    except DjangoValidationError as exc:
        raise ServiceError(
            "weak_password", "Choose a stronger password.", details={"password": exc.messages}
        ) from exc


def register_user(
    *, phone: str, password: str, full_name: str, email: str | None = None, request=None
) -> User:
    phone = normalize_phone(phone)
    email = email.strip().lower() if email else None
    candidate = User(phone=phone, email=email, full_name=full_name)
    _check_password(password, candidate)

    if User.objects.filter(phone=phone).exists():
        raise ServiceError(
            "phone_taken", "An account with this phone number already exists.", status_code=409
        )
    if email and User.objects.filter(email=email).exists():
        raise ServiceError(
            "email_taken", "An account with this email already exists.", status_code=409
        )
    try:
        with transaction.atomic():
            user = User.objects.create_user(
                phone, password, email=email, full_name=full_name.strip()
            )
            audit.record("user.registered", actor=user, obj=user, request=request)
    except IntegrityError as exc:
        # Lost a race with a concurrent registration of the same phone or email.
        raise ServiceError(
            "phone_taken", "An account with this phone number already exists.", status_code=409
        ) from exc
    issue_code(phone, OneTimeCode.Purpose.VERIFY_PHONE)
    return user


# --- One-time codes ------------------------------------------------------------


def _hash_code(phone: str, purpose: str, code: str) -> str:
    message = f"{phone}:{purpose}:{code}".encode()
    return hmac.new(settings.SECRET_KEY.encode(), message, hashlib.sha256).hexdigest()


def _code_sms(code: str) -> str:
    minutes = settings.OTP_TTL_SECONDS // 60
    return (
        f"SmartHotspot: nambari yako ya uthibitisho ni {code}. "
        f"Inaisha baada ya dakika {minutes}. Your code is {code}."
    )


def issue_code(phone: str, purpose: str) -> None:
    """Create a new code (replacing any unused one) and queue it by SMS.

    Limited to ``OTP_SEND_LIMIT`` sends per phone per hour, counted whether or not
    an account exists, so the limit cannot be used to discover accounts.
    """
    if ratelimit.is_limited(_OTP_SEND_SCOPE, phone, settings.OTP_SEND_LIMIT):
        raise ServiceError(
            "rate_limited",
            "Too many codes requested. Try again later.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    ratelimit.increment(_OTP_SEND_SCOPE, phone, settings.OTP_SEND_WINDOW_SECONDS)

    code = f"{secrets.randbelow(10**settings.OTP_LENGTH):0{settings.OTP_LENGTH}d}"
    now = timezone.now()
    with transaction.atomic():
        OneTimeCode.objects.filter(phone=phone, purpose=purpose, consumed_at__isnull=True).update(
            consumed_at=now
        )
        otp = OneTimeCode.objects.create(
            phone=phone,
            purpose=purpose,
            code_hash=_hash_code(phone, purpose, code),
            expires_at=now + timedelta(seconds=settings.OTP_TTL_SECONDS),
        )
        notifications.queue_message(
            channel="sms",
            recipient=phone,
            body=_code_sms(code),
            idempotency_key=f"otp:{otp.id}",
        )
    logger.info("otp_issued", extra={"purpose": purpose, "phone": mask_phone(phone)})


def verify_code(phone: str, purpose: str, code: str) -> None:
    """Consume a valid code or raise. Failed attempts are saved before the error is raised."""
    failure: ServiceError | None = None
    with transaction.atomic():
        otp = (
            OneTimeCode.objects.select_for_update()
            .filter(phone=phone, purpose=purpose, consumed_at__isnull=True)
            .order_by("-created_at")
            .first()
        )
        if otp is None:
            failure = ServiceError("otp_invalid", "The code is not valid. Request a new one.")
        elif otp.expires_at <= timezone.now():
            failure = ServiceError("otp_expired", "The code has expired. Request a new one.")
        elif otp.attempts >= settings.OTP_MAX_ATTEMPTS:
            failure = ServiceError(
                "otp_locked",
                "Too many wrong codes. Request a new one.",
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            )
        elif not hmac.compare_digest(otp.code_hash, _hash_code(phone, purpose, code or "")):
            otp.attempts += 1
            otp.save(update_fields=["attempts"])
            remaining = settings.OTP_MAX_ATTEMPTS - otp.attempts
            failure = ServiceError(
                "otp_invalid",
                "The code is not correct.",
                details={"attempts_remaining": remaining},
            )
        else:
            otp.consumed_at = timezone.now()
            otp.save(update_fields=["consumed_at"])
    if failure is not None:
        raise failure


def request_phone_verification(phone: str) -> None:
    phone = normalize_phone(phone)
    user = User.objects.filter(phone=phone, phone_verified_at__isnull=True).first()
    if user is None:
        # Still counts toward the send limit, so the reply reveals nothing.
        ratelimit.increment(_OTP_SEND_SCOPE, phone, settings.OTP_SEND_WINDOW_SECONDS)
        return
    issue_code(phone, OneTimeCode.Purpose.VERIFY_PHONE)


def verify_phone(*, phone: str, code: str, request=None) -> User:
    phone = normalize_phone(phone)
    verify_code(phone, OneTimeCode.Purpose.VERIFY_PHONE, code)
    with transaction.atomic():
        user = User.objects.select_for_update().get(phone=phone)
        if user.phone_verified_at is None:
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at", "updated_at"])
            audit.record("user.phone_verified", actor=user, obj=user, request=request)
    return user


# --- Login ---------------------------------------------------------------------


def _client_ip(request) -> str:
    return request.META.get("REMOTE_ADDR", "unknown")


def _too_many_failures(phone: str, ip: str) -> bool:
    limit = settings.LOGIN_FAILURE_LIMIT
    return ratelimit.is_limited(_LOGIN_ACCOUNT_SCOPE, phone, limit) or ratelimit.is_limited(
        _LOGIN_IP_SCOPE, ip, limit
    )


def _record_failure(phone: str, ip: str, request, reason: str) -> None:
    window = settings.LOGIN_FAILURE_WINDOW_SECONDS
    ratelimit.increment(_LOGIN_ACCOUNT_SCOPE, phone, window)
    ratelimit.increment(_LOGIN_IP_SCOPE, ip, window)
    audit.record(
        "auth.login_failed",
        request=request,
        details={"phone": mask_phone(phone), "reason": reason},
    )


def _verify_totp(device: TotpDevice, code: str) -> bool:
    """Check a code and refuse one already used (replay protection)."""
    secret = crypto.decrypt(device.secret_enc, context=f"totp:{device.user_id}")
    timecode = pyotp.TOTP(secret).verify_and_get_timecode(code or "", valid_window=1)
    if timecode is False:
        return False
    if device.last_used_timecode is not None and timecode <= device.last_used_timecode:
        return False
    device.last_used_timecode = timecode
    device.save(update_fields=["last_used_timecode", "updated_at"])
    return True


def login_user(*, request, phone: str, password: str, totp_code: str | None = None) -> User:
    phone = normalize_phone(phone)
    ip = _client_ip(request)
    if _too_many_failures(phone, ip):
        raise ServiceError(
            "too_many_attempts",
            "Too many failed sign-ins. Wait 15 minutes and try again.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )

    user = authenticate(request, username=phone, password=password)
    if user is None:
        _record_failure(phone, ip, request, "invalid_credentials")
        raise ServiceError(
            "invalid_credentials",
            "Phone number or password is incorrect.",
            status_code=status.HTTP_401_UNAUTHORIZED,
        )

    device = TotpDevice.objects.filter(user=user, confirmed_at__isnull=False).first()
    if device is not None:
        if not totp_code:
            raise ServiceError(
                "totp_required",
                "Enter the code from your authenticator app.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )
        with transaction.atomic():
            device = TotpDevice.objects.select_for_update().get(pk=device.pk)
            valid = _verify_totp(device, totp_code)
        if not valid:
            _record_failure(phone, ip, request, "totp_invalid")
            raise ServiceError(
                "totp_invalid",
                "The authenticator code is not correct.",
                status_code=status.HTTP_401_UNAUTHORIZED,
            )

    login(request, user)
    request.session[MFA_SESSION_KEY] = device is not None
    ratelimit.reset(_LOGIN_ACCOUNT_SCOPE, phone)
    audit.record("auth.login", actor=user, obj=user, request=request)
    return user


def logout_user(request) -> None:
    user = request.user
    audit.record("auth.logout", actor=user, obj=user, request=request)
    logout(request)


# --- Password reset --------------------------------------------------------------


def request_password_reset(phone: str) -> None:
    phone = normalize_phone(phone)
    if User.objects.filter(phone=phone, is_active=True).exists():
        issue_code(phone, OneTimeCode.Purpose.RESET_PASSWORD)
        return
    # Same limit and same answer whether or not the account exists.
    if ratelimit.is_limited(_OTP_SEND_SCOPE, phone, settings.OTP_SEND_LIMIT):
        raise ServiceError(
            "rate_limited",
            "Too many codes requested. Try again later.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    ratelimit.increment(_OTP_SEND_SCOPE, phone, settings.OTP_SEND_WINDOW_SECONDS)


def confirm_password_reset(*, phone: str, code: str, new_password: str, request=None) -> None:
    phone = normalize_phone(phone)
    user = User.objects.filter(phone=phone, is_active=True).first()
    if user is not None:
        _check_password(new_password, user)
    verify_code(phone, OneTimeCode.Purpose.RESET_PASSWORD, code)
    if user is None:  # Cannot happen with a valid code, but never trust that.
        raise ServiceError("otp_invalid", "The code is not valid. Request a new one.")
    with transaction.atomic():
        user.set_password(new_password)  # Changing the hash ends every existing session.
        user.save(update_fields=["password", "updated_at"])
        audit.record("user.password_reset", actor=user, obj=user, request=request)
    ratelimit.reset(_LOGIN_ACCOUNT_SCOPE, phone)


# --- Two-factor ------------------------------------------------------------------


def start_totp_setup(user: User, request=None) -> dict:
    """Create (or replace) an unconfirmed authenticator secret and return its URI."""
    if user.two_factor_enabled:
        raise ServiceError(
            "totp_already_enabled", "Two-factor is already turned on.", status_code=409
        )
    secret = pyotp.random_base32()
    with transaction.atomic():
        # Two set-ups at once (a double click, two tabs) take turns on the user's row, so the
        # later one replaces the earlier secret instead of failing on the one-device rule.
        locked = User.objects.select_for_update().get(pk=user.pk)
        # Re-check under the lock: a confirmation that landed after the check above must
        # still block a new secret, or the insert below fails on the one-device rule.
        if TotpDevice.objects.filter(user=locked, confirmed_at__isnull=False).exists():
            raise ServiceError(
                "totp_already_enabled", "Two-factor is already turned on.", status_code=409
            )
        TotpDevice.objects.filter(user=locked, confirmed_at__isnull=True).delete()
        TotpDevice.objects.create(
            user=locked, secret_enc=crypto.encrypt(secret, context=f"totp:{locked.id}")
        )
        audit.record("user.totp_setup_started", actor=user, obj=user, request=request)
    uri = pyotp.TOTP(secret).provisioning_uri(name=user.phone, issuer_name=settings.TOTP_ISSUER)
    return {"secret": secret, "otpauth_uri": uri}


_TOTP_CONFIRM_SCOPE = "totp_confirm"
_TOTP_CONFIRM_LIMIT = 5
_TOTP_CONFIRM_WINDOW_SECONDS = 10 * 60


def confirm_totp_setup(*, request, user: User, code: str) -> None:
    identity = str(user.id)
    if ratelimit.is_limited(_TOTP_CONFIRM_SCOPE, identity, _TOTP_CONFIRM_LIMIT):
        raise ServiceError(
            "too_many_attempts",
            "Too many wrong codes. Wait 10 minutes and try again.",
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
        )
    with transaction.atomic():
        device = (
            TotpDevice.objects.select_for_update()
            .filter(user=user, confirmed_at__isnull=True)
            .first()
        )
        if device is None:
            raise ServiceError("totp_not_started", "Start two-factor setup first.", status_code=409)
        if not _verify_totp(device, code):
            ratelimit.increment(_TOTP_CONFIRM_SCOPE, identity, _TOTP_CONFIRM_WINDOW_SECONDS)
            raise ServiceError("totp_invalid", "The authenticator code is not correct.")
        device.confirmed_at = timezone.now()
        device.save(update_fields=["confirmed_at", "updated_at"])
        audit.record("user.totp_enabled", actor=user, obj=user, request=request)
    request.session[MFA_SESSION_KEY] = True
