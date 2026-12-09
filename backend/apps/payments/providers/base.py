"""The interface every mobile money aggregator adapter implements (SDD 8.5, FR-155).

Adapters translate; they never touch the database. Every call that can move money
carries SmartHotspot's own idempotency key, so a retried call cannot charge twice.
"""

from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from enum import StrEnum
from typing import Protocol


class ProviderStatus(StrEnum):
    PENDING = "pending"
    SUCCESSFUL = "successful"
    FAILED = "failed"
    UNKNOWN = "unknown"


class ProviderError(Exception):
    """The aggregator could not be reached, or refused the request."""


class SignatureError(ProviderError):
    """A callback's signature, timestamp or format is not acceptable (NFR-017)."""


@dataclass
class StartResult:
    provider_ref: str
    status: ProviderStatus = ProviderStatus.PENDING
    raw: dict = field(default_factory=dict)


@dataclass
class StatusResult:
    status: ProviderStatus
    amount_tzs: int | None = None
    provider_ref: str = ""
    raw: dict = field(default_factory=dict)


@dataclass
class CallbackEvent:
    event_id: str
    reference: str
    status: ProviderStatus
    amount_tzs: int | None = None
    provider_ref: str = ""
    occurred_at: datetime | None = None
    raw: dict = field(default_factory=dict)


@dataclass
class RefundResult:
    ok: bool
    provider_ref: str = ""
    error: str = ""


@dataclass
class ReportLine:
    reference: str
    status: ProviderStatus
    amount_tzs: int
    provider_ref: str = ""


class PaymentProvider(Protocol):
    name: str

    def verify_merchant(self, *, merchant) -> None:
        """Raise ProviderError if the stored credentials do not work."""

    def start_payment(
        self, *, merchant, reference: str, msisdn: str, amount_tzs: int, description: str
    ) -> StartResult: ...

    def query_status(self, *, merchant, reference: str) -> StatusResult: ...

    def verify_callback(
        self, *, headers: Mapping[str, str], body: bytes, params: Mapping[str, str] | None = None
    ) -> CallbackEvent:
        """Check and parse one callback. ``params`` holds the webhook URL's parameters."""

    def refund(
        self, *, merchant, payment, amount_tzs: int, idempotency_key: str
    ) -> RefundResult: ...

    def fetch_report(self, *, merchant, day: date) -> list[ReportLine]: ...


REDACTED_KEYS = {
    "msisdn",
    "phone",
    "phone_number",
    "account_number",
    "accountNumber",
    "name",
    "password",
}


def redact(payload):
    """Copy of a provider payload without phone numbers or names, for payment_events."""
    if isinstance(payload, dict):
        return {
            key: ("***" if key in REDACTED_KEYS else redact(value))
            for key, value in payload.items()
        }
    if isinstance(payload, list):
        return [redact(item) for item in payload]
    return payload
