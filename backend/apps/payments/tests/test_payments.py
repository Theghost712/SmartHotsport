"""Online purchase end to end with the fake provider (SDD 7.1 to 7.3, 8.3, 8.4)."""

import json
from datetime import timedelta

import pytest
from django.db import connection
from django.utils import timezone

from apps.customers.models import Consent, Customer
from apps.devices.drivers.fake import FakeDriver
from apps.ledger import services as ledger
from apps.ledger.models import LedgerTransaction
from apps.notifications.models import OutboxMessage
from apps.payments import services
from apps.payments.models import ActivationJob, MerchantAccount, Payment, PaymentEvent
from apps.payments.providers.fake import FakeProvider
from apps.vouchers.models import Voucher

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_fakes():
    FakeProvider.fail_start = False
    FakeProvider.fail_refund = False
    FakeProvider.report_overrides = {}
    FakeDriver.logins = []
    FakeDriver.unreachable = set()
    yield


@pytest.fixture
def shop(hotspot):
    MerchantAccount.objects.create(
        business=hotspot.business,
        provider="fake",
        external_merchant_id="M-100",
        credentials_enc="x",
        status=MerchantAccount.Status.VERIFIED,
        verified_at=timezone.now(),
    )
    return hotspot


def start(client, shop, *, msisdn="0754 123 456", mac="AA:BB:CC:00:11:22", consent=True):
    return client.post(
        "/p/api/payments",
        json.dumps(
            {
                "location_id": str(shop.location.id),
                "package_id": str(shop.package.id),
                "msisdn": msisdn,
                "mac": mac,
                "consent": consent,
            }
        ),
        content_type="application/json",
    )


def callback(client, reference, status="successful", *, event_id=None):
    FakeProvider.settle(reference, status)
    body, headers = FakeProvider.callback(reference, status, event_id=event_id)
    return client.post(
        "/webhooks/payments/fake/",
        body,
        content_type="application/json",
        **{f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()},
    )


def poll(client, reference, token):
    return client.get(f"/p/api/payments/{reference}", {"token": token})


class TestStart:
    def test_start_creates_pending_payment_customer_and_consent(self, client, shop):
        response = start(client, shop)
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["status"] == "pending" and body["expires_in"] == 300
        payment = Payment.objects.for_business(shop.business).get(reference=body["reference"])
        assert payment.msisdn == "+255754123456"
        assert payment.amount_tzs == shop.package.price_tzs
        assert payment.provider_ref.startswith("FK")
        assert Customer.objects.for_business(shop.business).get().phone == "+255754123456"
        assert Consent.objects.filter(customer=payment.customer).count() == 1
        assert FakeProvider.state(payment.reference)["status"] == "pending"

    def test_consent_is_required(self, client, shop):
        response = start(client, shop, consent=False)
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "consent_required"

    def test_no_selling_without_verified_merchant_account(self, client, shop):
        MerchantAccount.objects.for_business(shop.business).update(status="pending")
        assert start(client, shop).json()["error"]["code"] == "selling_unavailable"
        page = client.get(f"/p/{shop.location.id}/")
        assert b'"selling": false' in page.content

    def test_portal_page_sells_with_verified_account(self, client, shop):
        assert b'"selling": true' in client.get(f"/p/{shop.location.id}/").content

    def test_package_not_offered_here(self, client, shop, make_package):
        other = make_package(shop.business, name="Elsewhere")
        response = client.post(
            "/p/api/payments",
            json.dumps(
                {
                    "location_id": str(shop.location.id),
                    "package_id": str(other.id),
                    "msisdn": "0754123456",
                    "consent": True,
                }
            ),
            content_type="application/json",
        )
        assert response.json()["error"]["code"] == "package_unavailable"

    def test_invalid_number(self, client, shop):
        assert start(client, shop, msisdn="12").json()["error"]["code"] == "invalid_phone"

    def test_blocked_number_cannot_buy(self, client, shop):
        Customer.objects.create(
            business=shop.business, phone="+255754123456", blocked_at=timezone.now()
        )
        response = start(client, shop)
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "customer_blocked"

    def test_five_starts_per_device_then_429(self, client, shop):
        codes = [start(client, shop, msisdn=f"075412300{i}").status_code for i in range(6)]
        assert codes == [201] * 5 + [429]

    def test_provider_down_fails_payment_with_503(self, client, shop):
        FakeProvider.fail_start = True
        response = start(client, shop)
        assert response.status_code == 503
        assert response.json()["error"]["code"] == "provider_unavailable"
        payment = Payment.objects.for_business(shop.business).get()
        assert payment.status == "failed"


class TestConfirmation:
    def test_callback_completes_the_sale_in_one_go(self, client, shop):
        body = start(client, shop).json()
        response = callback(client, body["reference"])
        assert response.status_code == 200 and response.json()["status"] == "processed"

        payment = Payment.objects.for_business(shop.business).get(reference=body["reference"])
        assert payment.status == "successful" and payment.confirmed_by == "callback"
        voucher = payment.voucher
        assert voucher.status == Voucher.Status.SOLD and voucher.channel == "online"
        tx = LedgerTransaction.objects.get(payment_id=payment.pk)
        assert tx.kind == "sale"
        assert ledger.balances(shop.business.pk) == {
            "aggregator_clearing": 1000,
            "sales_revenue": -1000,
        }
        sms = OutboxMessage.objects.get(idempotency_key=f"sms:payment:{payment.pk}")
        assert sms.recipient == "+255754123456"
        assert ActivationJob.objects.for_business(shop.business).get(payment=payment)

        status = poll(client, body["reference"], body["token"]).json()
        assert status["status"] == "successful"
        assert status["voucher_code"] == voucher.code
        assert status["voucher_code_display"].replace(" ", "") == voucher.code

    def test_repeated_callbacks_change_nothing(self, client, shop):
        body = start(client, shop).json()
        callback(client, body["reference"], event_id="e1")
        assert callback(client, body["reference"], event_id="e1").json()["status"] == "duplicate"
        assert callback(client, body["reference"], event_id="e2").json()["status"] == "processed"
        assert Voucher.objects.for_business(shop.business).filter(channel="online").count() == 1
        assert LedgerTransaction.objects.filter(kind="sale").count() == 1
        assert OutboxMessage.objects.filter(idempotency_key__startswith="sms:payment").count() == 1

    def test_bad_signature_is_refused_and_recorded(self, client, shop):
        body = start(client, shop).json()
        payload, headers = FakeProvider.callback(body["reference"], "successful")
        headers["X-Fake-Signature"] = "0" * 64
        response = client.post(
            "/webhooks/payments/fake/",
            payload,
            content_type="application/json",
            HTTP_X_FAKE_TIMESTAMP=headers["X-Fake-Timestamp"],
            HTTP_X_FAKE_SIGNATURE=headers["X-Fake-Signature"],
        )
        assert response.status_code == 401
        assert PaymentEvent.objects.filter(signature_ok=False).count() == 1
        assert Payment.objects.for_business(shop.business).get().status == "pending"

    def test_unknown_provider_is_404(self, client):
        assert client.post("/webhooks/payments/nope/", b"{}", content_type="x").status_code == 404

    def test_unknown_reference_is_stored_and_answered_200(self, client, shop):
        FakeProvider.settle("SHNOTOURS999", "successful", 500)
        body, headers = FakeProvider.callback("SHNOTOURS999", "successful")
        response = client.post(
            "/webhooks/payments/fake/",
            body,
            content_type="application/json",
            HTTP_X_FAKE_TIMESTAMP=headers["X-Fake-Timestamp"],
            HTTP_X_FAKE_SIGNATURE=headers["X-Fake-Signature"],
        )
        assert response.json()["status"] == "unknown_reference"
        assert PaymentEvent.objects.get(outcome="unknown_reference").payment is None

    def test_callback_saying_success_is_checked_with_the_provider(self, client, shop):
        body = start(client, shop).json()
        payload, headers = FakeProvider.callback(body["reference"], "successful")  # not settled
        client.post(
            "/webhooks/payments/fake/",
            payload,
            content_type="application/json",
            HTTP_X_FAKE_TIMESTAMP=headers["X-Fake-Timestamp"],
            HTTP_X_FAKE_SIGNATURE=headers["X-Fake-Signature"],
        )
        assert Payment.objects.for_business(shop.business).get().status == "pending"

    def test_declined_payment_fails(self, client, shop):
        body = start(client, shop).json()
        callback(client, body["reference"], "failed")
        assert poll(client, body["reference"], body["token"]).json()["status"] == "failed"
        assert OutboxMessage.objects.filter(
            idempotency_key__startswith="sms:payment-failed"
        ).exists()

    def test_amount_mismatch_is_held_for_review(self, client, shop):
        body = start(client, shop).json()
        FakeProvider.settle(body["reference"], "successful", amount_tzs=100)
        payment = Payment.objects.for_business(shop.business).get()
        services.confirm(payment, source="callback")
        payment.refresh_from_db()
        assert payment.status == "pending" and payment.needs_review
        assert payment.voucher is None

    def test_wrong_token_sees_nothing(self, client, shop):
        body = start(client, shop).json()
        callback(client, body["reference"])
        assert poll(client, body["reference"], "guess").status_code == 404

    def test_poll_asks_provider_when_callback_is_late(self, client, shop):
        body = start(client, shop).json()
        FakeProvider.settle(body["reference"], "successful")
        Payment.all_objects.filter(reference=body["reference"]).update(
            created_at=timezone.now() - timedelta(seconds=30)
        )
        result = poll(client, body["reference"], body["token"]).json()
        assert result["status"] == "successful" and result["voucher_code"]
        assert Payment.objects.for_business(shop.business).get().confirmed_by == "poll"


class TestExpiry:
    def test_pending_payment_expires_after_five_minutes(self, client, shop):
        body = start(client, shop).json()
        Payment.all_objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        assert services.expire_pending() == 1
        assert poll(client, body["reference"], body["token"]).json()["status"] == "expired"

    def test_late_success_after_expiry_still_issues_code_by_sms(self, client, shop):
        body = start(client, shop).json()
        Payment.all_objects.update(expires_at=timezone.now() - timedelta(seconds=1))
        services.expire_pending()
        callback(client, body["reference"])
        payment = Payment.objects.for_business(shop.business).get()
        assert payment.status == "successful"
        assert OutboxMessage.objects.filter(idempotency_key=f"sms:payment:{payment.pk}").exists()
        assert not ActivationJob.all_objects.filter(payment=payment).exists()


def _open_session(voucher, device):
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                                 acctstarttime, acctupdatetime, acctsessiontime,
                                 acctinputoctets, acctoutputoctets, callingstationid)
            VALUES ('a1', 'a1', %s, %s, now(), now(), 0, 0, 0, 'AA:BB:CC:00:11:22')
            """,
            [voucher.code, device.tunnel_ip],
        )


class TestActivation:
    def _paid(self, client, shop):
        body = start(client, shop).json()
        callback(client, body["reference"])
        ActivationJob.all_objects.update(next_attempt_at=timezone.now())
        return Payment.objects.for_business(shop.business).get()

    def test_router_login_when_no_session_started(self, client, shop):
        payment = self._paid(client, shop)
        assert services.run_activation_jobs() == {"login_sent": 1}
        assert FakeDriver.logins == [
            (str(shop.device.id), payment.voucher.code, "AA:BB:CC:00:11:22", "127.0.0.1")
        ]
        job = ActivationJob.all_objects.get()
        assert job.attempts == 1 and job.next_attempt_at > timezone.now()

    def test_open_session_means_done(self, client, shop):
        payment = self._paid(client, shop)
        _open_session(payment.voucher, shop.device)
        assert services.run_activation_jobs() == {"succeeded": 1}
        assert FakeDriver.logins == []

    def test_unreachable_router_retries_then_gives_up(self, client, shop):
        self._paid(client, shop)
        FakeDriver.unreachable = {str(shop.device.id)}
        assert services.run_activation_jobs() == {"retry": 1}
        assert "timeout" in ActivationJob.all_objects.get().last_error
        ActivationJob.all_objects.update(next_attempt_at=timezone.now(), give_up_at=timezone.now())
        assert services.run_activation_jobs() == {"gave_up": 1}
