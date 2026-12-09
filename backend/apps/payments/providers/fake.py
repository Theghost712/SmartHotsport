"""A provider that behaves like an aggregator, for tests, demos and the pilot lab (SDD 8.5).

State lives in the cache so a callback sent by ``manage.py fake_payment`` is seen by
the web process. Callbacks are signed with HMAC-SHA256 over ``timestamp.body`` and
must be under 5 minutes old, the same rules a real adapter enforces.
"""

import hashlib
import hmac
import json
import secrets
import time
from collections.abc import Mapping
from datetime import date

from django.conf import settings
from django.core.cache import cache
from django.utils.dateparse import parse_datetime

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

_TTL = 3 * 24 * 3600
MAX_SKEW_SECONDS = 300


def _key(reference: str) -> str:
    return f"fakepay:{reference}"


def sign(body: bytes, timestamp: int) -> str:
    secret = settings.FAKE_PROVIDER_SECRET.encode()
    return hmac.new(secret, f"{timestamp}.".encode() + body, hashlib.sha256).hexdigest()


class FakeProvider:
    name = "fake"
    #: Set by tests to make the next calls fail.
    fail_start = False
    fail_refund = False
    #: References whose day report should be returned, per day.
    report_overrides: dict = {}

    # --- helpers for tests and the fake_payment command --------------------------
    @staticmethod
    def state(reference: str) -> dict | None:
        return cache.get(_key(reference))

    @classmethod
    def settle(cls, reference: str, status: str, amount_tzs: int | None = None) -> dict:
        state = cls.state(reference) or {"reference": reference, "provider_ref": "", "amount": 0}
        state["status"] = status
        if amount_tzs is not None:
            state["amount"] = amount_tzs
        cache.set(_key(reference), state, _TTL)
        return state

    @classmethod
    def callback(cls, reference: str, status: str, *, event_id: str | None = None):
        """Body and headers of a signed callback, as the aggregator would send it."""
        state = cls.state(reference) or {}
        body = json.dumps(
            {
                "event_id": event_id or secrets.token_hex(8),
                "reference": reference,
                "transaction_id": state.get("provider_ref", ""),
                "status": status,
                "amount": state.get("amount"),
                "msisdn": state.get("msisdn", ""),
            }
        ).encode()
        timestamp = int(time.time())
        headers = {"X-Fake-Timestamp": str(timestamp), "X-Fake-Signature": sign(body, timestamp)}
        return body, headers

    # --- the provider interface ------------------------------------------------
    def verify_merchant(self, *, merchant) -> None:
        if merchant.external_merchant_id.startswith("bad"):
            raise ProviderError("The aggregator does not recognise this merchant ID")

    def start_payment(self, *, merchant, reference, msisdn, amount_tzs, description):
        if self.fail_start:
            raise ProviderError("aggregator unavailable")
        existing = self.state(reference)
        if existing:  # same idempotency key: same answer, no second prompt
            return StartResult(provider_ref=existing["provider_ref"])
        provider_ref = "FK" + secrets.token_hex(6).upper()
        cache.set(
            _key(reference),
            {
                "reference": reference,
                "provider_ref": provider_ref,
                "amount": amount_tzs,
                "msisdn": msisdn,
                "status": "pending",
                "day": date.today().isoformat(),
            },
            _TTL,
        )
        return StartResult(provider_ref=provider_ref, raw={"accepted": True})

    def query_status(self, *, merchant, reference):
        state = self.state(reference)
        if state is None:
            return StatusResult(status=ProviderStatus.UNKNOWN)
        return StatusResult(
            status=ProviderStatus(state["status"]),
            amount_tzs=state["amount"],
            provider_ref=state["provider_ref"],
            raw={"status": state["status"]},
        )

    def verify_callback(
        self, *, headers: Mapping[str, str], body: bytes, params: Mapping[str, str] | None = None
    ) -> CallbackEvent:
        lowered = {key.lower(): value for key, value in headers.items()}
        try:
            timestamp = int(lowered.get("x-fake-timestamp", ""))
        except ValueError as exc:
            raise SignatureError("missing timestamp") from exc
        if abs(time.time() - timestamp) > MAX_SKEW_SECONDS:
            raise SignatureError("timestamp outside 5 minutes")
        given = lowered.get("x-fake-signature", "")
        if not hmac.compare_digest(given, sign(body, timestamp)):
            raise SignatureError("bad signature")
        try:
            data = json.loads(body)
            status = ProviderStatus(data["status"])
            return CallbackEvent(
                event_id=str(data["event_id"]),
                reference=str(data["reference"]),
                status=status,
                amount_tzs=data.get("amount"),
                provider_ref=str(data.get("transaction_id") or ""),
                occurred_at=parse_datetime(data["occurred_at"])
                if data.get("occurred_at")
                else None,
                raw=data,
            )
        except (ValueError, KeyError, TypeError) as exc:
            raise SignatureError("malformed callback") from exc

    def refund(self, *, merchant, payment, amount_tzs, idempotency_key):
        if self.fail_refund:
            return RefundResult(ok=False, error="aggregator refused the refund")
        refund_key = f"fakepay-refund:{idempotency_key}"
        ref = cache.get(refund_key) or "RF" + secrets.token_hex(6).upper()
        cache.set(refund_key, ref, _TTL)
        return RefundResult(ok=True, provider_ref=ref)

    def fetch_report(self, *, merchant, day: date) -> list[ReportLine]:
        if day.isoformat() in self.report_overrides:
            return list(self.report_overrides[day.isoformat()])
        raise ProviderError("The fake provider keeps no daily reports; set report_overrides")
