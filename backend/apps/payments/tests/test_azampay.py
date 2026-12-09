"""AzamPay adapter: checkout, callbacks, status, and the purchase flow end to end (ADR 0002).

AzamPay itself is replaced by ``Stub``, which stands in for ``azampay._send``.
"""

import base64
import json
import os
import subprocess
import sys
import urllib.error
from datetime import timedelta
from io import BytesIO, StringIO
from types import SimpleNamespace

import pytest
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, padding, rsa
from django.core.management import CommandError, call_command
from django.utils import timezone

from apps.core import crypto
from apps.ledger.models import LedgerTransaction
from apps.notifications.models import OutboxMessage
from apps.payments import reconciliation, services
from apps.payments.models import MerchantAccount, Payment, PaymentEvent, Refund
from apps.payments.providers import ProviderError, ProviderStatus, SignatureError, azampay
from apps.payments.providers.azampay import AzamPayProvider
from apps.vouchers.models import Voucher
from conftest import login

from .test_payments import start

pytestmark = pytest.mark.django_db

CREDS = {
    "app_name": "hotspot-app",
    "client_id": "client-123",
    "client_secret": "secret-456",
    "api_key": "api-key-789",
}


class Stub:
    """AzamPay's HTTP API, as far as the adapter uses it."""

    def __init__(self):
        self.calls = []
        expire = (timezone.now() + timedelta(hours=1)).isoformat()
        self.token = (
            200,
            {"data": {"accessToken": "tok-1", "expire": expire}, "success": True},
        )
        self.checkout = (
            200,
            {"success": True, "transactionId": "AZ123", "message": "Request in progress"},
        )
        self.partners = (200, [{"partnerName": "Airtel"}])
        self.checkout_unauthorised = 0

    def __call__(self, method, url, *, headers, body=None):
        self.calls.append(SimpleNamespace(method=method, url=url, headers=headers, body=body))
        if url == "https://auth.test/AppRegistration/GenerateToken":
            return self.token
        if url == "https://checkout.test/azampay/mno/checkout":
            if self.checkout_unauthorised:
                self.checkout_unauthorised -= 1
                return 401, None
            return self.checkout
        if url == "https://checkout.test/api/v1/Partner/GetPaymentPartners":
            return self.partners
        raise AssertionError(f"unexpected AzamPay call {method} {url}")

    def to(self, suffix):
        return [call for call in self.calls if call.url.endswith(suffix)]


@pytest.fixture(autouse=True)
def azampay_on(settings):
    settings.PAYMENT_PROVIDERS = {
        **settings.PAYMENT_PROVIDERS,
        "azampay": "apps.payments.providers.azampay.AzamPayProvider",
    }
    settings.AZAMPAY_AUTH_URL = "https://auth.test"
    settings.AZAMPAY_CHECKOUT_URL = "https://checkout.test"
    settings.AZAMPAY_CALLBACK_SECRET = "test-callback-secret"
    settings.AZAMPAY_CALLBACK_BASE_URL = "https://hotspot.test"
    settings.AZAMPAY_CALLBACK_PUBLIC_KEY = ""
    settings.AZAMPAY_CALLBACK_SIGNATURE_HASH = "sha256"
    settings.AZAMPAY_OPERATORS = ["Airtel", "Tigo", "Halopesa", "Mpesa"]


@pytest.fixture
def stub(monkeypatch):
    fake = Stub()
    monkeypatch.setattr(azampay, "_send", fake)
    return fake


def make_merchant(business, creds=None, *, status=MerchantAccount.Status.VERIFIED):
    merchant = MerchantAccount(
        business=business,
        provider="azampay",
        external_merchant_id="AZ-MERCHANT",
        status=status,
        verified_at=timezone.now() if status == MerchantAccount.Status.VERIFIED else None,
    )
    merchant.credentials_enc = crypto.encrypt(
        json.dumps(CREDS if creds is None else creds), context=f"merchant:{merchant.pk}"
    )
    merchant.save()
    return merchant


@pytest.fixture
def azshop(hotspot):
    hotspot.merchant = make_merchant(hotspot.business)
    return hotspot


def hook(merchant):
    return f"{merchant.pk}.{azampay.hook_token(merchant.pk)}"


def callback_body(reference, status="success", *, amount="1000", **extra):
    body = {
        "msisdn": "255754123456",
        "amount": amount,
        "message": "Payment completed",
        "utilityref": reference,
        "externalreference": reference,
        "operator": "Mpesa",
        "reference": "AZREF-1",
        "transid": "TX-1",
        "transactionstatus": status,
        "submerchantAcc": "",
        "clientId": CREDS["client_id"],
    }
    body.update(extra)
    return body


def post_callback(client, merchant, body, *, hook_value=None):
    value = hook(merchant) if hook_value is None else hook_value
    url = f"/webhooks/payments/azampay/{value}/" if value else "/webhooks/payments/azampay/"
    return client.post(url, json.dumps(body), content_type="application/json")


def verify(merchant, body, **params):
    if "hook" not in params:
        params["hook"] = hook(merchant)
    return AzamPayProvider().verify_callback(
        headers={}, body=json.dumps(body).encode(), params=params
    )


# --- numbers and networks ---------------------------------------------------------


class TestOperators:
    @pytest.mark.parametrize(
        ("msisdn", "operator"),
        [
            ("+255754123456", "Mpesa"),
            ("+255764123456", "Mpesa"),
            ("+255684123456", "Airtel"),
            ("+255784123456", "Airtel"),
            ("+255714123456", "Tigo"),
            ("+255654123456", "Tigo"),
            ("+255621123456", "Halopesa"),
        ],
    )
    def test_network_comes_from_the_number(self, msisdn, operator):
        assert azampay.operator_for(msisdn) == operator

    def test_networks_azampay_does_not_take_are_refused(self):
        with pytest.raises(ProviderError, match="does not take payments"):
            azampay.operator_for("+255734123456")  # TTCL

    def test_operators_can_be_switched_off(self, settings):
        settings.AZAMPAY_OPERATORS = ["Airtel"]
        with pytest.raises(ProviderError):
            azampay.operator_for("+255754123456")
        assert azampay.operator_for("+255784123456") == "Airtel"

    def test_account_number_has_no_plus_sign(self):
        assert azampay.account_number("+255754123456") == "255754123456"


# --- the HTTP layer ----------------------------------------------------------------


class Reply:
    def __init__(self, status, body):
        self.status, self._body = status, body

    def read(self, limit):
        return self._body[:limit]

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class TestSend:
    def test_only_http_urls_are_opened(self):
        with pytest.raises(ProviderError, match="https"):
            azampay._send("GET", "file:///etc/passwd", headers={})

    def test_json_body_and_reply(self, monkeypatch):
        seen = {}

        def fake_urlopen(request, timeout):
            seen.update(
                url=request.full_url, data=request.data, headers=dict(request.headers), t=timeout
            )
            return Reply(200, b'{"success": true}')

        monkeypatch.setattr(azampay.urllib.request, "urlopen", fake_urlopen)
        status, payload = azampay._send(
            "POST", "https://checkout.test/x", headers={"X-API-Key": "k"}, body={"a": 1}
        )
        assert (status, payload) == (200, {"success": True})
        assert json.loads(seen["data"]) == {"a": 1}
        assert seen["headers"]["Content-type"] == "application/json"
        assert seen["headers"]["X-api-key"] == "k"
        assert seen["t"] == 20

    def test_http_errors_return_their_status_and_body(self, monkeypatch):
        def fake_urlopen(request, timeout):
            raise urllib.error.HTTPError(
                request.full_url, 400, "Bad", {}, BytesIO(b'{"title": "One or more errors"}')
            )

        monkeypatch.setattr(azampay.urllib.request, "urlopen", fake_urlopen)
        assert azampay._send("GET", "https://checkout.test/x", headers={}) == (
            400,
            {"title": "One or more errors"},
        )

    def test_network_failure_is_a_provider_error(self, monkeypatch):
        def fake_urlopen(request, timeout):
            raise urllib.error.URLError("no route")

        monkeypatch.setattr(azampay.urllib.request, "urlopen", fake_urlopen)
        with pytest.raises(ProviderError, match="could not be reached"):
            azampay._send("GET", "https://checkout.test/x", headers={})

    def test_non_json_reply_is_none(self, monkeypatch):
        monkeypatch.setattr(
            azampay.urllib.request, "urlopen", lambda request, timeout: Reply(502, b"<html>")
        )
        assert azampay._send("GET", "https://checkout.test/x", headers={}) == (502, None)


# --- starting a payment ------------------------------------------------------------


class TestStartPayment:
    def start(self, merchant, reference="SH23456789AB", msisdn="+255754123456", amount=1000):
        return AzamPayProvider().start_payment(
            merchant=merchant,
            reference=reference,
            msisdn=msisdn,
            amount_tzs=amount,
            description="Mama Ntilie WiFi: 1 hour",
        )

    def test_token_then_checkout_with_both_headers(self, azshop, stub):
        result = self.start(azshop.merchant)
        assert result.provider_ref == "AZ123"
        assert result.status == ProviderStatus.PENDING
        assert result.raw["operator"] == "Mpesa"
        (token_call,) = stub.to("/GenerateToken")
        assert token_call.body == {
            "appName": "hotspot-app",
            "clientId": "client-123",
            "clientSecret": "secret-456",
        }
        (checkout,) = stub.to("/azampay/mno/checkout")
        assert checkout.method == "POST"
        assert checkout.headers == {"Authorization": "Bearer tok-1", "X-API-Key": "api-key-789"}
        assert checkout.body == {
            "accountNumber": "255754123456",
            "amount": "1000",
            "currency": "TZS",
            "externalId": "SH23456789AB",
            "provider": "Mpesa",
            "additionalProperties": {
                "reference": "SH23456789AB",
                "description": "Mama Ntilie WiFi: 1 hour",
            },
        }

    def test_token_is_reused(self, azshop, stub):
        self.start(azshop.merchant, reference="SH23456789AB")
        self.start(azshop.merchant, reference="SH23456789AC")
        assert len(stub.to("/GenerateToken")) == 1
        assert len(stub.to("/azampay/mno/checkout")) == 2

    def test_same_reference_prompts_once(self, azshop, stub):
        first = self.start(azshop.merchant)
        again = self.start(azshop.merchant)
        assert again.provider_ref == first.provider_ref and again.raw["repeated"] is True
        assert len(stub.to("/azampay/mno/checkout")) == 1

    def test_expired_token_is_renewed_once(self, azshop, stub):
        stub.checkout_unauthorised = 1
        assert self.start(azshop.merchant).provider_ref == "AZ123"
        assert len(stub.to("/GenerateToken")) == 2
        assert len(stub.to("/azampay/mno/checkout")) == 2

    def test_refused_checkout(self, azshop, stub):
        stub.checkout = (200, {"success": False, "message": "Insufficient balance"})
        with pytest.raises(ProviderError, match="Insufficient balance"):
            self.start(azshop.merchant)

    def test_validation_errors_are_reported(self, azshop, stub):
        stub.checkout = (400, {"title": "Invalid", "errors": {"accountNumber": ["bad number"]}})
        with pytest.raises(ProviderError, match="accountNumber"):
            self.start(azshop.merchant)

    def test_rejected_credentials(self, azshop, stub):
        stub.token = (423, {"message": "Invalid credentials", "success": False})
        with pytest.raises(ProviderError, match="client ID"):
            self.start(azshop.merchant)
        assert stub.to("/azampay/mno/checkout") == []

    def test_secrets_are_not_in_errors(self, azshop, stub):
        stub.token = (423, {"message": "Invalid credentials", "success": False})
        with pytest.raises(ProviderError) as info:
            self.start(azshop.merchant)
        assert "secret-456" not in str(info.value) and "api-key-789" not in str(info.value)

    def test_missing_details(self, hotspot, stub):
        merchant = make_merchant(hotspot.business, {"app_name": "x", "client_id": "y"})
        with pytest.raises(ProviderError, match="client_secret, api_key"):
            self.start(merchant)
        assert stub.calls == []

    def test_unreadable_details(self, hotspot, stub):
        merchant = make_merchant(hotspot.business)
        merchant.credentials_enc = "x"
        with pytest.raises(ProviderError, match="could not be read"):
            self.start(merchant)

    def test_unsupported_network_is_not_sent(self, azshop, stub):
        with pytest.raises(ProviderError):
            self.start(azshop.merchant, msisdn="+255734123456")
        assert stub.to("/azampay/mno/checkout") == []

    def test_zero_amount(self, azshop, stub):
        with pytest.raises(ProviderError, match="more than zero"):
            self.start(azshop.merchant, amount=0)


# --- verifying the merchant ----------------------------------------------------------


class TestVerifyMerchant:
    def test_good_details_verify(self, hotspot, stub):
        merchant = make_merchant(hotspot.business, status=MerchantAccount.Status.PENDING)
        services.verify_merchant(actor=hotspot.owner, business=hotspot.business)
        merchant.refresh_from_db()
        assert merchant.status == MerchantAccount.Status.VERIFIED
        assert stub.to("/GetPaymentPartners")[0].headers["X-API-Key"] == "api-key-789"

    def test_rejected_api_key(self, hotspot, stub):
        make_merchant(hotspot.business, status=MerchantAccount.Status.PENDING)
        stub.partners = (403, None)
        with pytest.raises(services.ServiceError):
            services.verify_merchant(actor=hotspot.owner, business=hotspot.business)
        merchant = MerchantAccount.objects.for_business(hotspot.business).get()
        assert merchant.status == MerchantAccount.Status.PENDING
        assert "API key" in merchant.last_error

    def test_callbacks_must_be_configured(self, hotspot, stub, settings):
        merchant = make_merchant(hotspot.business, status=MerchantAccount.Status.PENDING)
        settings.AZAMPAY_CALLBACK_SECRET = ""
        with pytest.raises(ProviderError, match="AZAMPAY_CALLBACK_SECRET"):
            AzamPayProvider().verify_merchant(merchant=merchant)
        assert stub.calls == []


# --- callbacks -------------------------------------------------------------------------


class TestVerifyCallback:
    def test_good_callback(self, azshop):
        event = verify(
            azshop.merchant,
            callback_body("SH23456789AB", amount="1000.00", password="pw", user="azam"),
        )
        assert event.reference == "SH23456789AB"
        assert event.status == ProviderStatus.SUCCESSFUL
        assert event.amount_tzs == 1000
        assert event.provider_ref == "TX-1"
        assert event.event_id == f"{azshop.merchant.pk}:TX-1:success"
        assert "password" not in event.raw and "user" not in event.raw
        assert event.raw["password_present"] is True

    @pytest.mark.parametrize(
        "value",
        ["", "no-dot-here", "not-a-uuid.abc", "00000000-0000-0000-0000-000000000000.wrong"],
    )
    def test_business_token_is_required(self, azshop, value):
        with pytest.raises(SignatureError):
            verify(azshop.merchant, callback_body("SH23456789AB"), hook=value)

    def test_token_of_another_business_does_not_fit(self, azshop):
        other = f"{azshop.merchant.pk}.{azampay.hook_token('11111111-1111-1111-1111-111111111111')}"
        with pytest.raises(SignatureError):
            verify(azshop.merchant, callback_body("SH23456789AB"), hook=other)

    def test_no_secret_no_callbacks(self, azshop, settings):
        value = hook(azshop.merchant)
        settings.AZAMPAY_CALLBACK_SECRET = ""
        with pytest.raises(SignatureError):
            verify(azshop.merchant, callback_body("SH23456789AB"), hook=value)

    @pytest.mark.parametrize("body", [b"not json", b"[1, 2]"])
    def test_malformed_body(self, azshop, body):
        with pytest.raises(SignatureError):
            AzamPayProvider().verify_callback(
                headers={}, body=body, params={"hook": hook(azshop.merchant)}
            )

    def test_reference_is_required(self, azshop):
        with pytest.raises(SignatureError, match="reference"):
            verify(azshop.merchant, callback_body("", externalreference=""))

    def test_our_reference_is_found_in_either_field(self, azshop):
        body = callback_body("AZ-UTILITY-9", externalreference="SH23456789AB")
        assert verify(azshop.merchant, body).reference == "SH23456789AB"

    @pytest.mark.parametrize(
        ("word", "status"),
        [
            ("success", ProviderStatus.SUCCESSFUL),
            ("SUCCESS", ProviderStatus.SUCCESSFUL),
            ("failure", ProviderStatus.FAILED),
            ("Failed", ProviderStatus.FAILED),
            ("cancelled", ProviderStatus.FAILED),
            ("pending", ProviderStatus.PENDING),
            ("something-new", ProviderStatus.UNKNOWN),
        ],
    )
    def test_status_words(self, azshop, word, status):
        assert verify(azshop.merchant, callback_body("SH23456789AB", word)).status == status

    @pytest.mark.parametrize("amount", ["10.50", "abc", None, "-5"])
    def test_success_needs_a_whole_amount(self, azshop, amount):
        event = verify(azshop.merchant, callback_body("SH23456789AB", amount=amount))
        assert event.status == ProviderStatus.UNKNOWN and event.raw["note"]

    def test_amount_with_commas(self, azshop):
        assert verify(azshop.merchant, callback_body("SH2", amount="1,500")).amount_tzs == 1500


@pytest.fixture
def rsa_key(settings):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    settings.AZAMPAY_CALLBACK_PUBLIC_KEY = (
        key.public_key()
        .public_bytes(serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo)
        .decode()
    )
    return key


def signed(key, body, algorithm=hashes.SHA256):
    message = f"{body['utilityref']}{body['externalreference']}".encode()
    body["signature"] = base64.b64encode(
        key.sign(message, padding.PKCS1v15(), algorithm())
    ).decode()
    return body


class TestCallbackSignature:
    def test_valid_signature(self, azshop, rsa_key):
        event = verify(azshop.merchant, signed(rsa_key, callback_body("SH23456789AB")))
        assert event.status == ProviderStatus.SUCCESSFUL and "signature" not in event.raw

    def test_key_with_escaped_newlines(self, azshop, rsa_key, settings):
        settings.AZAMPAY_CALLBACK_PUBLIC_KEY = settings.AZAMPAY_CALLBACK_PUBLIC_KEY.replace(
            "\n", "\\n"
        )
        assert verify(azshop.merchant, signed(rsa_key, callback_body("SH23456789AB")))

    def test_sha512(self, azshop, rsa_key, settings):
        settings.AZAMPAY_CALLBACK_SIGNATURE_HASH = "sha512"
        body = signed(rsa_key, callback_body("SH23456789AB"), hashes.SHA512)
        assert verify(azshop.merchant, body).reference == "SH23456789AB"

    def test_missing_signature(self, azshop, rsa_key):
        with pytest.raises(SignatureError):
            verify(azshop.merchant, callback_body("SH23456789AB"))

    def test_tampered_callback(self, azshop, rsa_key):
        body = signed(rsa_key, callback_body("SH23456789AB"))
        body["utilityref"] = body["externalreference"] = "SH23456789AC"
        with pytest.raises(SignatureError):
            verify(azshop.merchant, body)

    def test_garbage_signature(self, azshop, rsa_key):
        with pytest.raises(SignatureError):
            verify(azshop.merchant, callback_body("SH23456789AB", signature="%%%"))

    def test_key_must_be_rsa(self, azshop, settings):
        settings.AZAMPAY_CALLBACK_PUBLIC_KEY = (
            ec.generate_private_key(ec.SECP256R1())
            .public_key()
            .public_bytes(
                serialization.Encoding.PEM, serialization.PublicFormat.SubjectPublicKeyInfo
            )
            .decode()
        )
        with pytest.raises(SignatureError, match="RSA"):
            verify(azshop.merchant, callback_body("SH23456789AB", signature="AA=="))

    def test_unknown_hash(self, azshop, rsa_key, settings):
        settings.AZAMPAY_CALLBACK_SIGNATURE_HASH = "md5"
        with pytest.raises(SignatureError, match="HASH"):
            verify(azshop.merchant, signed(rsa_key, callback_body("SH23456789AB")))


# --- status ----------------------------------------------------------------------------


class TestQueryStatus:
    def status(self, merchant, reference="SH23456789AB"):
        return AzamPayProvider().query_status(merchant=merchant, reference=reference)

    def test_unknown_before_anything(self, azshop):
        assert self.status(azshop.merchant).status == ProviderStatus.UNKNOWN

    def test_pending_after_start(self, azshop, stub):
        TestStartPayment().start(azshop.merchant)
        result = self.status(azshop.merchant)
        assert result.status == ProviderStatus.PENDING and result.provider_ref == "AZ123"

    def test_answer_comes_from_the_verified_callback(self, azshop):
        verify(azshop.merchant, callback_body("SH23456789AB", amount="2000"))
        result = self.status(azshop.merchant)
        assert result.status == ProviderStatus.SUCCESSFUL
        assert result.amount_tzs == 2000 and result.provider_ref == "TX-1"
        assert result.raw["source"] == "callback" and result.raw["operator"] == "Mpesa"

    def test_success_is_never_undone(self, azshop):
        verify(azshop.merchant, callback_body("SH23456789AB"))
        verify(azshop.merchant, callback_body("SH23456789AB", "failure", transid="TX-2"))
        assert self.status(azshop.merchant).status == ProviderStatus.SUCCESSFUL

    def test_failure_can_become_success(self, azshop):
        verify(azshop.merchant, callback_body("SH23456789AB", "failure"))
        assert self.status(azshop.merchant).status == ProviderStatus.FAILED
        verify(azshop.merchant, callback_body("SH23456789AB"))
        assert self.status(azshop.merchant).status == ProviderStatus.SUCCESSFUL

    def test_callback_password_must_match_when_saved(self, hotspot):
        merchant = make_merchant(hotspot.business, {**CREDS, "callback_password": "pw-1"})
        verify(merchant, callback_body("SH23456789AB", password="wrong"))
        result = self.status(merchant)
        assert result.status == ProviderStatus.UNKNOWN and "password" in result.raw["rejected"]
        verify(merchant, callback_body("SH23456789AC", password="pw-1"))
        assert self.status(merchant, "SH23456789AC").status == ProviderStatus.SUCCESSFUL

    def test_missing_password_when_one_is_saved(self, hotspot):
        merchant = make_merchant(hotspot.business, {**CREDS, "callback_password": "pw-1"})
        verify(merchant, callback_body("SH23456789AB"))
        assert self.status(merchant).status == ProviderStatus.UNKNOWN

    def test_client_id_must_match(self, azshop):
        verify(azshop.merchant, callback_body("SH23456789AB", clientId="someone-else"))
        assert self.status(azshop.merchant).status == ProviderStatus.UNKNOWN

    def test_callbacks_are_kept_per_business(self, azshop, make_business):
        other = make_merchant(make_business(name="Other WiFi"))
        verify(other, callback_body("SH23456789AB"))
        assert self.status(azshop.merchant).status == ProviderStatus.UNKNOWN
        assert self.status(other).status == ProviderStatus.SUCCESSFUL

    def test_no_merchant(self):
        with pytest.raises(ProviderError):
            AzamPayProvider().query_status(merchant=None, reference="SH23456789AB")


# --- refunds and reports ---------------------------------------------------------------


class TestRefundAndReport:
    def test_refund_is_refused_with_instructions(self, azshop):
        result = AzamPayProvider().refund(
            merchant=azshop.merchant, payment=None, amount_tzs=1000, idempotency_key="k"
        )
        assert result.ok is False and "manual" in result.error

    def test_reconciliation_records_that_there_is_no_report(self, azshop):
        run = reconciliation.reconcile_business(azshop.merchant, timezone.localdate())
        assert run.status == "error" and "no daily report" in run.error


# --- the purchase end to end -------------------------------------------------------------


def started(client, azshop, stub, msisdn="0754 123 456") -> Payment:
    response = start(client, azshop, msisdn=msisdn)
    assert response.status_code == 201, response.json()
    return Payment.objects.for_business(azshop.business).get(reference=response.json()["reference"])


class TestPurchase:
    def test_start_through_the_portal(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        assert payment.provider == "azampay" and payment.status == "pending"
        assert payment.provider_ref == "AZ123"
        (checkout,) = stub.to("/azampay/mno/checkout")
        assert checkout.body["accountNumber"] == "255754123456"
        assert checkout.body["amount"] == str(azshop.package.price_tzs)
        assert checkout.body["externalId"] == payment.reference

    def test_aggregator_down_fails_the_payment(self, client, azshop, stub):
        stub.checkout = (503, None)
        response = start(client, azshop)
        assert response.status_code == 503
        assert Payment.objects.for_business(azshop.business).get().status == "failed"

    def test_successful_callback_sells_the_voucher(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        body = callback_body(payment.reference, amount=str(payment.amount_tzs))
        response = post_callback(client, azshop.merchant, body)
        assert response.status_code == 200 and response.json() == {"status": "processed"}
        payment.refresh_from_db()
        assert payment.status == "successful" and payment.confirmed_by == "callback"
        assert Voucher.all_objects.get(pk=payment.voucher_id).status == "sold"
        assert LedgerTransaction.objects.filter(payment_id=payment.pk).exists()
        assert OutboxMessage.objects.filter(idempotency_key=f"sms:payment:{payment.pk}").exists()
        event = PaymentEvent.objects.get(payment=payment, kind="callback")
        assert event.signature_ok and event.payload["msisdn"] == "***"

    def test_repeated_callback_is_a_duplicate(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        body = callback_body(payment.reference, amount=str(payment.amount_tzs))
        post_callback(client, azshop.merchant, body)
        again = post_callback(client, azshop.merchant, body)
        assert again.json() == {"status": "duplicate"}
        assert Voucher.all_objects.filter(business=azshop.business, channel="online").count() == 1

    def test_failure_callback(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        post_callback(client, azshop.merchant, callback_body(payment.reference, "failure"))
        payment.refresh_from_db()
        assert payment.status == "failed"
        assert OutboxMessage.objects.filter(
            idempotency_key=f"sms:payment-failed:{payment.pk}"
        ).exists()

    def test_different_amount_goes_to_review(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        post_callback(client, azshop.merchant, callback_body(payment.reference, amount="1"))
        payment.refresh_from_db()
        assert payment.status == "pending" and payment.needs_review

    @pytest.mark.parametrize("value", ["", "garbage"])
    def test_callback_without_the_business_token_is_rejected(self, client, azshop, stub, value):
        payment = started(client, azshop, stub)
        body = callback_body(payment.reference, amount=str(payment.amount_tzs))
        response = post_callback(client, azshop.merchant, body, hook_value=value)
        assert response.status_code == 401
        payment.refresh_from_db()
        assert payment.status == "pending"
        assert PaymentEvent.objects.filter(signature_ok=False, provider="azampay").exists()

    def test_another_business_cannot_confirm_this_payment(
        self, client, azshop, stub, make_business
    ):
        payment = started(client, azshop, stub)
        other = make_merchant(make_business(name="Other WiFi"))
        body = callback_body(payment.reference, amount=str(payment.amount_tzs))
        assert post_callback(client, other, body).status_code == 200
        payment.refresh_from_db()
        assert payment.status == "pending" and payment.voucher_id is None

    def test_late_callback_after_expiry_still_sells(self, client, azshop, stub):
        payment = started(client, azshop, stub)
        Payment.all_objects.filter(pk=payment.pk).update(expires_at=timezone.now())
        assert services.expire_pending() == 1
        body = callback_body(payment.reference, amount=str(payment.amount_tzs))
        post_callback(client, azshop.merchant, body)
        payment.refresh_from_db()
        assert payment.status == "successful" and payment.voucher_id

    def test_portal_poll_sees_the_callback(self, client, azshop, stub):
        response = start(client, azshop)
        reference, token = response.json()["reference"], response.json()["token"]
        payment = Payment.objects.for_business(azshop.business).get(reference=reference)
        verify(azshop.merchant, callback_body(reference, amount=str(payment.amount_tzs)))
        Payment.all_objects.filter(pk=payment.pk).update(
            created_at=timezone.now() - timedelta(seconds=30)
        )
        polled = client.get(f"/p/api/payments/{reference}", {"token": token})
        assert polled.json()["status"] == "successful"

    def test_provider_refund_is_refused_and_voucher_kept(self, client, api, azshop, stub):
        payment = started(client, azshop, stub)
        post_callback(
            client,
            azshop.merchant,
            callback_body(payment.reference, amount=str(payment.amount_tzs)),
        )
        payment.refresh_from_db()
        login(api, azshop.owner)
        response = api.post(
            f"/api/v1/businesses/{azshop.business.id}/payments/{payment.id}/refunds",
            {"method": "aggregator", "reason": "test"},
            format="json",
        )
        assert response.status_code == 502
        assert "manual" in response.json()["error"]["details"]["provider_message"]
        assert Refund.objects.for_business(azshop.business).get().status == "failed"
        assert Voucher.all_objects.get(pk=payment.voucher_id).status == "sold"


# --- callback URL for the business ------------------------------------------------------


class TestCallbackUrl:
    def test_merchant_api_shows_the_callback_url(self, api, azshop):
        login(api, azshop.owner)
        body = api.get(f"/api/v1/businesses/{azshop.business.id}/merchant-account").json()
        assert body["callback_url"] == (
            f"https://hotspot.test/webhooks/payments/azampay/{hook(azshop.merchant)}/"
        )
        assert "credentials" not in body

    def test_other_providers_have_none(self, api, hotspot):
        MerchantAccount.objects.create(
            business=hotspot.business,
            provider="fake",
            external_merchant_id="M-1",
            credentials_enc="x",
        )
        login(api, hotspot.owner)
        body = api.get(f"/api/v1/businesses/{hotspot.business.id}/merchant-account").json()
        assert body["callback_url"] is None

    def test_tokens_differ_between_businesses(self, azshop, make_business):
        other = make_merchant(make_business(name="Other WiFi"))
        assert azampay.hook_token(azshop.merchant.pk) != azampay.hook_token(other.pk)

    def test_management_command(self, azshop):
        out = StringIO()
        call_command("azampay_callback_url", str(azshop.business.id), stdout=out)
        assert out.getvalue().strip() == azampay.callback_url(azshop.merchant)

    def test_management_command_errors(self, hotspot, settings):
        with pytest.raises(CommandError, match="no merchant account"):
            call_command("azampay_callback_url", str(hotspot.business.id))
        MerchantAccount.objects.create(
            business=hotspot.business, provider="fake", external_merchant_id="M", credentials_enc=""
        )
        with pytest.raises(CommandError, match="not AzamPay"):
            call_command("azampay_callback_url", str(hotspot.business.id))
        settings.PAYMENT_PROVIDERS = {"fake": "apps.payments.providers.fake.FakeProvider"}
        with pytest.raises(CommandError, match="not enabled"):
            call_command("azampay_callback_url", str(hotspot.business.id))


# --- settings ---------------------------------------------------------------------------


PRODUCTION_ENV = {
    "DJANGO_ENV": "production",
    "DJANGO_SECRET_KEY": "x" * 50,
    "SMARTHOTSPOT_ENCRYPTION_KEYS": "k1:" + base64.b64encode(b"k" * 32).decode(),
    "RADIUS_SECRET_KEY": "radiuskey",
}


def run_settings(env, code="import config.settings"):
    """Import the settings module in a fresh process that sees only ``env``."""
    from django.conf import settings

    # A fixed interpreter running code written in this file, not outside input.
    return subprocess.run(  # noqa: S603
        [sys.executable, "-c", code],
        cwd=str(settings.BASE_DIR),
        env={"PATH": os.environ.get("PATH", ""), **env},
        capture_output=True,
        text=True,
        timeout=60,
        check=False,
    )


def import_settings(**env):
    return run_settings({**PRODUCTION_ENV, **env})


class TestSettings:
    PROVIDER = "azampay=apps.payments.providers.azampay.AzamPayProvider"

    def test_production_needs_a_callback_secret(self):
        result = import_settings(PAYMENT_PROVIDERS=self.PROVIDER)
        assert result.returncode != 0 and "AZAMPAY_CALLBACK_SECRET" in result.stderr

    def test_production_with_a_secret_starts(self):
        result = import_settings(PAYMENT_PROVIDERS=self.PROVIDER, AZAMPAY_CALLBACK_SECRET="s3")
        assert result.returncode == 0, result.stderr

    def test_production_without_azampay_needs_no_secret(self):
        assert import_settings().returncode == 0

    def test_environment_must_be_known(self):
        result = import_settings(AZAMPAY_ENVIRONMENT="staging")
        assert result.returncode != 0 and "AZAMPAY_ENVIRONMENT" in result.stderr

    def test_production_urls(self):
        code = (
            "import config.settings as s;"
            "print(s.AZAMPAY_AUTH_URL, s.AZAMPAY_CHECKOUT_URL, *s.AZAMPAY_OPERATORS)"
        )
        result = run_settings(
            {
                "DJANGO_ENV": "development",
                "AZAMPAY_ENVIRONMENT": "production",
                "AZAMPAY_OPERATORS": "Airtel,Tigo",
            },
            code,
        )
        assert result.stdout.split() == [
            "https://authenticator.azampay.co.tz",
            "https://checkout.azampay.co.tz",
            "Airtel",
            "Tigo",
        ], result.stderr
