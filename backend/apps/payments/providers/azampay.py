"""AzamPay mobile money adapter (SDD 8.5, FR-155). Decisions: docs/adr/0002.

What AzamPay offers and how each method of the provider interface uses it:

* ``start_payment``: ``POST {checkout}/azampay/mno/checkout`` with a bearer token from
  ``POST {auth}/AppRegistration/GenerateToken`` and the app's ``X-API-Key``. AzamPay
  pushes a PIN prompt to the customer's phone; the network (``provider``) is chosen
  from the number.
* ``verify_callback``: AzamPay posts the result to the callback URL registered in its
  portal. The callback carries no timestamp and, unless AzamPay signs it, no
  signature, so the URL itself carries a per-business secret
  (``/webhooks/payments/azampay/<merchant id>.<token>/``). When the AzamPay public key
  is configured the RSA signature over ``utilityref + externalreference`` is required
  as well, and when the business saved a callback password it must match.
* ``query_status``: AzamPay has no status API for checkout collections (its
  transaction status endpoint covers disbursements), so the answer is the last
  verified callback for this business and reference, remembered in the cache.
* ``refund`` and ``fetch_report``: AzamPay has no refund or daily report API for
  checkouts. Refunds are recorded as manual; reconciliation reports the gap.

Adapters translate; they never touch the database.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import logging
import re
import urllib.error
import urllib.request
import uuid
from collections.abc import Mapping
from datetime import UTC, date
from decimal import Decimal, InvalidOperation

import phonenumbers
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding, rsa
from django.conf import settings
from django.core.cache import cache
from django.utils import timezone
from django.utils.dateparse import parse_datetime
from phonenumbers import carrier

from apps.core import crypto

from .base import (
    CallbackEvent,
    ProviderError,
    ProviderStatus,
    RefundResult,
    ReportLine,
    SignatureError,
    StartResult,
    StatusResult,
)

logger = logging.getLogger(__name__)

NAME = "azampay"
REQUIRED_CREDENTIALS = ("app_name", "client_id", "client_secret", "api_key")
UNREADABLE = "The saved AzamPay details could not be read; save them again"
OPTIONAL_CREDENTIALS = ("callback_password",)

# Mobile network (as named in libphonenumber's carrier data) -> AzamPay "provider".
OPERATORS = {
    "vodacom": "Mpesa",
    "airtel": "Airtel",
    "yas": "Tigo",
    "tigo": "Tigo",
    "zantel": "Tigo",
    "viettel": "Halopesa",
    "halotel": "Halopesa",
}

SUCCESS_WORDS = {"success", "successful", "succeeded", "completed", "complete", "paid"}
FAILURE_WORDS = {
    "failure",
    "failed",
    "fail",
    "rejected",
    "cancelled",
    "canceled",
    "declined",
    "expired",
    "error",
    "timeout",
    "timedout",
}
PENDING_WORDS = {"pending", "processing", "initiated", "inprogress", "in_progress"}

# Keys never kept in what the adapter returns (PaymentEvent payloads) or caches.
SECRET_KEYS = {"password", "signature", "user"}

REFERENCE_PATTERN = re.compile(r"^SH[0-9A-Z]{10}$")
STATE_TTL_SECONDS = 7 * 24 * 3600
TOKEN_MAX_TTL_SECONDS = 50 * 60
TOKEN_MIN_TTL_SECONDS = 60
MAX_RESPONSE_BYTES = 1_000_000

HASHES = {"sha256": hashes.SHA256, "sha384": hashes.SHA384, "sha512": hashes.SHA512}


# --- small helpers ----------------------------------------------------------------


def operator_for(msisdn: str) -> str:
    """The AzamPay provider for a number, or ProviderError when AzamPay cannot take it."""
    try:
        number = phonenumbers.parse(msisdn, settings.SMARTHOTSPOT_DEFAULT_REGION)
    except phonenumbers.NumberParseException as exc:
        raise ProviderError("The phone number is not valid") from exc
    network = carrier.name_for_number(number, "en").strip()
    operator = OPERATORS.get(network.lower())
    if operator is None or operator not in settings.AZAMPAY_OPERATORS:
        raise ProviderError(f"AzamPay does not take payments from {network or 'this'} numbers")
    return operator


def account_number(msisdn: str) -> str:
    """AzamPay wants ``255...`` with no plus sign."""
    return msisdn.strip().lstrip("+").replace(" ", "")


def hook_token(merchant_id) -> str:
    secret = settings.AZAMPAY_CALLBACK_SECRET
    if not secret:
        raise ProviderError("AZAMPAY_CALLBACK_SECRET is not set, so callbacks cannot be checked")
    message = f"azampay-callback:{merchant_id}".encode()
    return hmac.new(secret.encode(), message, hashlib.sha256).hexdigest()[:40]


def callback_url(merchant) -> str:
    """The URL the business registers as its callback in the AzamPay portal."""
    hook = f"{merchant.pk}.{hook_token(merchant.pk)}"
    return f"{settings.AZAMPAY_CALLBACK_BASE_URL}/webhooks/payments/{NAME}/{hook}/"


def _start_key(merchant_id, reference: str) -> str:
    return f"azampay:start:{merchant_id}:{reference}"


def _callback_key(merchant_id, reference: str) -> str:
    return f"azampay:callback:{merchant_id}:{reference}"


def _sha256(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def _status(word) -> ProviderStatus:
    text = str(word or "").strip().lower().replace(" ", "")
    if text in SUCCESS_WORDS:
        return ProviderStatus.SUCCESSFUL
    if text in FAILURE_WORDS:
        return ProviderStatus.FAILED
    if text in PENDING_WORDS:
        return ProviderStatus.PENDING
    return ProviderStatus.UNKNOWN


def _amount(value) -> int | None:
    """Whole TZS from AzamPay's amount ("1000", "1000.00" or 1000), else None."""
    if value is None or isinstance(value, bool):
        return None
    try:
        amount = Decimal(str(value).replace(",", "").strip())
    except (InvalidOperation, ValueError):
        return None
    if not amount.is_finite() or amount < 0 or amount != amount.to_integral_value():
        return None
    return int(amount)


def _our_reference(fields: Mapping) -> str:
    """SmartHotspot's reference, which AzamPay echoes from ``externalId``."""
    extra = fields.get("additionalproperties")
    candidates = [
        fields.get("utilityref"),
        fields.get("externalreference"),
        fields.get("externalid"),
        extra.get("reference") if isinstance(extra, Mapping) else None,
    ]
    texts = [str(item).strip() for item in candidates if isinstance(item, str | int) and item]
    for text in texts:
        if REFERENCE_PATTERN.match(text):
            return text
    return texts[0] if texts else ""


def _message(payload, status: int) -> str:
    """A short, secret-free description of an AzamPay error response."""
    text = ""
    if isinstance(payload, Mapping):
        for key in ("message", "msg", "title", "error"):
            if payload.get(key):
                text = str(payload[key])
                break
        errors = payload.get("errors")
        if isinstance(errors, Mapping) and errors:
            details = "; ".join(f"{key}: {value}" for key, value in errors.items())
            text = f"{text} ({details})" if text else details
    text = text or f"HTTP {status}"
    return f"AzamPay: {text}"[:200]


def _token_ttl(expire) -> int:
    expires_at = parse_datetime(str(expire)) if expire else None
    if expires_at is None:
        return 5 * 60
    if timezone.is_naive(expires_at):
        expires_at = expires_at.replace(tzinfo=UTC)
    seconds = int((expires_at - timezone.now()).total_seconds()) - 60
    return max(TOKEN_MIN_TTL_SECONDS, min(TOKEN_MAX_TTL_SECONDS, seconds))


def _send(method: str, url: str, *, headers: dict, body: dict | None = None):
    """One HTTP call. Returns (status, parsed JSON or None). Tests replace this."""
    data = None if body is None else json.dumps(body).encode()
    request_headers = {"Accept": "application/json", **headers}
    if data is not None:
        request_headers["Content-Type"] = "application/json"
    if not url.startswith(("https://", "http://")):
        raise ProviderError("AzamPay URLs must start with https://")
    # The scheme is checked above, so file: and custom schemes cannot reach urlopen.
    request = urllib.request.Request(  # noqa: S310
        url, data=data, method=method, headers=request_headers
    )
    try:
        with urllib.request.urlopen(  # noqa: S310
            request, timeout=settings.AZAMPAY_TIMEOUT_SECONDS
        ) as reply:
            status, raw = reply.status, reply.read(MAX_RESPONSE_BYTES)
    except urllib.error.HTTPError as exc:
        status, raw = exc.code, (exc.read(MAX_RESPONSE_BYTES) if exc.fp else b"")
    except (urllib.error.URLError, TimeoutError, OSError, ValueError) as exc:
        raise ProviderError(f"AzamPay could not be reached ({exc.__class__.__name__})") from exc
    try:
        return status, json.loads(raw) if raw else None
    except ValueError:
        return status, None


# --- the adapter -------------------------------------------------------------------


class AzamPayProvider:
    name = NAME

    # credentials and token ------------------------------------------------------------
    def credentials(self, merchant) -> dict:
        if merchant is None:
            raise ProviderError("The business has no AzamPay merchant account")
        try:
            raw = crypto.decrypt(merchant.credentials_enc, context=f"merchant:{merchant.pk}")
            stored = json.loads(raw)
        except (crypto.DecryptionError, ValueError, TypeError) as exc:
            raise ProviderError(UNREADABLE) from exc
        if not isinstance(stored, Mapping):
            raise ProviderError(UNREADABLE)
        creds = {key: str(stored.get(key) or "").strip() for key in REQUIRED_CREDENTIALS}
        missing = [key for key, value in creds.items() if not value]
        if missing:
            raise ProviderError(f"AzamPay details are missing: {', '.join(missing)}")
        for key in OPTIONAL_CREDENTIALS:
            creds[key] = str(stored.get(key) or "").strip()
        return creds

    @staticmethod
    def _token_key(merchant, creds: dict) -> str:
        fingerprint = _sha256(
            f"{creds['app_name']}\0{creds['client_id']}\0{creds['client_secret']}"
        )
        return f"azampay:token:{merchant.pk}:{fingerprint[:16]}"

    def _token(self, merchant, creds: dict, *, fresh: bool = False) -> str:
        key = self._token_key(merchant, creds)
        if not fresh:
            token = cache.get(key)
            if token:
                return token
        status, payload = _send(
            "POST",
            f"{settings.AZAMPAY_AUTH_URL}/AppRegistration/GenerateToken",
            headers={},
            body={
                "appName": creds["app_name"],
                "clientId": creds["client_id"],
                "clientSecret": creds["client_secret"],
            },
        )
        data = payload.get("data") if isinstance(payload, Mapping) else None
        token = data.get("accessToken") if isinstance(data, Mapping) else None
        if status >= 300 or not token or not isinstance(token, str):
            raise ProviderError(
                "AzamPay did not accept the app name, client ID or client secret "
                f"({_message(payload, status)})"
            )
        cache.set(key, token, _token_ttl(data.get("expire")))
        return token

    def _authed(self, merchant, creds: dict, method: str, path: str, body: dict | None = None):
        """Call the checkout API; on 401 get a new token once and retry."""
        url = f"{settings.AZAMPAY_CHECKOUT_URL}{path}"
        for attempt in range(2):
            token = self._token(merchant, creds, fresh=attempt == 1)
            headers = {"Authorization": f"Bearer {token}", "X-API-Key": creds["api_key"]}
            status, payload = _send(method, url, headers=headers, body=body)
            if status != 401:
                return status, payload
            cache.delete(self._token_key(merchant, creds))
        return status, payload

    # the provider interface ----------------------------------------------------------
    def verify_merchant(self, *, merchant) -> None:
        creds = self.credentials(merchant)
        hook_token(merchant.pk)  # callbacks must be checkable before selling starts
        self._token(merchant, creds, fresh=True)
        status, payload = self._authed(merchant, creds, "GET", "/api/v1/Partner/GetPaymentPartners")
        if status in (401, 403):
            raise ProviderError("AzamPay did not accept the API key (X-API-Key)")
        if status >= 300:
            raise ProviderError(_message(payload, status))

    def start_payment(self, *, merchant, reference, msisdn, amount_tzs, description):
        creds = self.credentials(merchant)
        existing = cache.get(_start_key(merchant.pk, reference))
        if existing:  # same idempotency key: same answer, no second prompt
            return StartResult(
                provider_ref=existing["provider_ref"],
                raw={"operator": existing["operator"], "repeated": True},
            )
        operator = operator_for(msisdn)
        if int(amount_tzs) <= 0:
            raise ProviderError("The amount must be more than zero")
        body = {
            "accountNumber": account_number(msisdn),
            "amount": str(int(amount_tzs)),
            "currency": "TZS",
            "externalId": reference,
            "provider": operator,
            "additionalProperties": {"reference": reference, "description": description[:60]},
        }
        status, payload = self._authed(merchant, creds, "POST", "/azampay/mno/checkout", body)
        if status >= 300 or not isinstance(payload, Mapping) or payload.get("success") is not True:
            raise ProviderError(_message(payload, status))
        provider_ref = str(payload.get("transactionId") or "")[:120]
        cache.set(
            _start_key(merchant.pk, reference),
            {"provider_ref": provider_ref, "operator": operator},
            STATE_TTL_SECONDS,
        )
        return StartResult(
            provider_ref=provider_ref,
            raw={"operator": operator, "message": str(payload.get("message") or "")[:200]},
        )

    def query_status(self, *, merchant, reference):
        if merchant is None:
            raise ProviderError("The business has no AzamPay merchant account")
        started = cache.get(_start_key(merchant.pk, reference)) or {}
        state = cache.get(_callback_key(merchant.pk, reference))
        if state is None:
            return StatusResult(
                status=ProviderStatus.PENDING if started else ProviderStatus.UNKNOWN,
                provider_ref=started.get("provider_ref", ""),
                raw={"source": "no_callback_yet"},
            )
        problem = self._callback_problem(state, self.credentials(merchant))
        if problem:
            logger.warning("azampay callback not trusted", extra={"reason": problem})
            return StatusResult(
                status=ProviderStatus.UNKNOWN, raw={"source": "callback", "rejected": problem}
            )
        return StatusResult(
            status=ProviderStatus(state["status"]),
            amount_tzs=state.get("amount"),
            provider_ref=state.get("provider_ref") or started.get("provider_ref", ""),
            raw={
                "source": "callback",
                "operator": state.get("operator", ""),
                "message": state.get("message", ""),
            },
        )

    def verify_callback(
        self, *, headers: Mapping[str, str], body: bytes, params: Mapping[str, str] | None = None
    ) -> CallbackEvent:
        merchant_id = self._merchant_from_hook((params or {}).get("hook", ""))
        try:
            data = json.loads(body)
        except (ValueError, TypeError) as exc:
            raise SignatureError("malformed callback") from exc
        if not isinstance(data, dict):
            raise SignatureError("malformed callback")
        fields = {str(key).lower(): value for key, value in data.items()}
        if settings.AZAMPAY_CALLBACK_PUBLIC_KEY:
            self._check_signature(fields)
        reference = _our_reference(fields)
        if not reference:
            raise SignatureError("callback without a reference")
        word = str(fields.get("transactionstatus") or "").strip().lower()
        status = _status(word)
        amount = _amount(fields.get("amount"))
        note = ""
        if status == ProviderStatus.SUCCESSFUL and amount is None:
            status, note = ProviderStatus.UNKNOWN, "success without a readable amount"
        provider_ref = ""
        for key in ("transid", "reference", "mnoreference"):
            if fields.get(key):
                provider_ref = str(fields[key]).strip()[:120]
                break
        self._remember(merchant_id, reference, fields, status, amount, provider_ref, note)
        event_ref = provider_ref or hashlib.sha256(body).hexdigest()[:32]
        raw = {key: value for key, value in data.items() if str(key).lower() not in SECRET_KEYS}
        raw["password_present"] = bool(fields.get("password"))
        if note:
            raw["note"] = note
        return CallbackEvent(
            event_id=f"{merchant_id}:{event_ref}:{word or 'none'}"[:120],
            reference=reference,
            status=status,
            amount_tzs=amount,
            provider_ref=provider_ref,
            occurred_at=None,
            raw=raw,
        )

    def refund(self, *, merchant, payment, amount_tzs, idempotency_key):
        return RefundResult(
            ok=False,
            error=(
                "AzamPay has no refund API for mobile money checkouts. Send the money back "
                "from the AzamPay portal, then record the refund as manual."
            ),
        )

    def fetch_report(self, *, merchant, day: date) -> list[ReportLine]:
        raise ProviderError(
            "AzamPay has no daily report API for checkouts; compare with the statement in the "
            "AzamPay portal"
        )

    def callback_url(self, merchant) -> str:
        return callback_url(merchant)

    # callback checks --------------------------------------------------------------------
    @staticmethod
    def _merchant_from_hook(hook: str) -> str:
        merchant_id, sep, token = str(hook or "").rpartition(".")
        if not sep:
            raise SignatureError("callback URL without the business token")
        try:
            merchant_id = str(uuid.UUID(merchant_id))
        except ValueError as exc:
            raise SignatureError("callback URL with a malformed business token") from exc
        try:
            expected = hook_token(merchant_id)
        except ProviderError as exc:
            raise SignatureError(str(exc)) from exc
        if not hmac.compare_digest(token, expected):
            raise SignatureError("callback URL with a wrong business token")
        return merchant_id

    @staticmethod
    def _check_signature(fields: Mapping) -> None:
        pem = settings.AZAMPAY_CALLBACK_PUBLIC_KEY.replace("\\n", "\n").encode()
        algorithm = HASHES.get(settings.AZAMPAY_CALLBACK_SIGNATURE_HASH.lower())
        if algorithm is None:
            raise SignatureError("unsupported AZAMPAY_CALLBACK_SIGNATURE_HASH")
        try:
            key = serialization.load_pem_public_key(pem)
        except ValueError as exc:
            raise SignatureError("AZAMPAY_CALLBACK_PUBLIC_KEY is not a PEM public key") from exc
        if not isinstance(key, rsa.RSAPublicKey):
            raise SignatureError("AZAMPAY_CALLBACK_PUBLIC_KEY is not an RSA key")
        message = f"{fields.get('utilityref') or ''}{fields.get('externalreference') or ''}"
        try:
            signature = base64.b64decode(str(fields.get("signature") or ""), validate=True)
            if not signature:
                raise SignatureError("callback without a signature")
            key.verify(signature, message.encode(), padding.PKCS1v15(), algorithm())
        except (InvalidSignature, binascii.Error, ValueError) as exc:
            raise SignatureError("bad signature") from exc

    @staticmethod
    def _remember(merchant_id, reference, fields, status, amount, provider_ref, note) -> None:
        """Keep the verified callback for query_status; a success is never undone."""
        key = _callback_key(merchant_id, reference)
        previous = cache.get(key)
        if previous and previous["status"] == ProviderStatus.SUCCESSFUL:
            return
        password = fields.get("password")
        cache.set(
            key,
            {
                "status": str(status),
                "amount": amount,
                "provider_ref": provider_ref,
                "operator": str(fields.get("operator") or "")[:40],
                "message": str(fields.get("message") or "")[:200],
                "client_id": str(fields.get("clientid") or "").strip(),
                "password_sha256": _sha256(str(password)) if password else "",
                "note": note,
            },
            STATE_TTL_SECONDS,
        )

    @staticmethod
    def _callback_problem(state: Mapping, creds: Mapping) -> str:
        """Checks that need the business's own details. Returns why it is not trusted."""
        if creds.get("callback_password"):
            given = state.get("password_sha256", "")
            if not given or not hmac.compare_digest(given, _sha256(creds["callback_password"])):
                return "callback password does not match"
        client_id = state.get("client_id", "")
        if client_id and not hmac.compare_digest(client_id, creds["client_id"]):
            return "callback client ID does not match"
        return ""
