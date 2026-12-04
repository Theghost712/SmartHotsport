"""Refunds, merchant account, reconciliation and the admin views (SDD 7.4, 7.5, 8.2)."""

from datetime import timedelta

import pytest
from django.utils import timezone

from apps.audit.models import AuditLog
from apps.core import crypto
from apps.ledger import services as ledger
from apps.notifications.models import OutboxMessage
from apps.payments import reconciliation
from apps.payments.models import (
    MerchantAccount,
    Payment,
    ReconciliationItem,
    ReconciliationRun,
    Refund,
)
from apps.payments.providers.base import ProviderStatus, ReportLine
from apps.payments.providers.fake import FakeProvider
from apps.tenancy.models import BusinessMember
from apps.vouchers.models import Voucher
from conftest import login

from .test_payments import callback, start

pytestmark = pytest.mark.django_db


@pytest.fixture(autouse=True)
def _reset_fakes():
    FakeProvider.fail_start = False
    FakeProvider.fail_refund = False
    FakeProvider.report_overrides = {}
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


def paid(client, shop, msisdn="0754123456") -> Payment:
    body = start(client, shop, msisdn=msisdn).json()
    callback(client, body["reference"])
    return Payment.objects.for_business(shop.business).get(reference=body["reference"])


def refund_url(shop, payment):
    return f"/api/v1/businesses/{shop.business.id}/payments/{payment.id}/refunds"


class TestRefunds:
    def test_manual_refund_reverses_everything(self, client, api, shop):
        payment = paid(client, shop)
        login(api, shop.owner)
        response = api.post(
            refund_url(shop, payment), {"method": "manual", "reason": "Paid twice"}, format="json"
        )
        assert response.status_code == 201, response.json()
        assert response.json()["status"] == "completed"
        payment.refresh_from_db()
        assert payment.status == "refunded"
        assert Voucher.all_objects.get(pk=payment.voucher_id).status == "refunded"
        balances = ledger.balances(shop.business.pk)
        assert balances["sales_revenue"] == -1000
        assert balances["refunds"] == 1000
        assert balances["cash_on_hand"] == -1000  # paid back by hand
        assert OutboxMessage.objects.filter(idempotency_key__startswith="sms:refund:").exists()
        assert AuditLog.objects.filter(action="refund.completed").exists()

    def test_aggregator_refund_comes_out_of_clearing(self, client, api, shop):
        payment = paid(client, shop)
        login(api, shop.owner)
        api.post(refund_url(shop, payment), {"method": "aggregator", "reason": "x"}, format="json")
        assert ledger.balances(shop.business.pk)["aggregator_clearing"] == 0
        assert Refund.objects.for_business(shop.business).get().provider_ref.startswith("RF")

    def test_used_voucher_cannot_be_refunded(self, client, api, shop):
        payment = paid(client, shop)
        Voucher.all_objects.filter(pk=payment.voucher_id).update(used_seconds=60)
        login(api, shop.owner)
        response = api.post(
            refund_url(shop, payment), {"method": "manual", "reason": "x"}, format="json"
        )
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "voucher_used"

    def test_failed_aggregator_refund_restores_the_voucher(self, client, api, shop):
        payment = paid(client, shop)
        FakeProvider.fail_refund = True
        login(api, shop.owner)
        response = api.post(
            refund_url(shop, payment), {"method": "aggregator", "reason": "x"}, format="json"
        )
        assert response.status_code == 502
        assert Voucher.all_objects.get(pk=payment.voucher_id).status == "sold"
        assert Refund.objects.for_business(shop.business).get().status == "failed"
        payment.refresh_from_db()
        assert payment.status == "successful"

    def test_idempotency_key_returns_the_same_refund(self, client, api, shop):
        payment = paid(client, shop)
        login(api, shop.owner)
        first = api.post(
            refund_url(shop, payment),
            {"method": "manual", "reason": "x"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="k-1",
        )
        second = api.post(
            refund_url(shop, payment),
            {"method": "manual", "reason": "x"},
            format="json",
            HTTP_IDEMPOTENCY_KEY="k-1",
        )
        assert first.json()["id"] == second.json()["id"]
        assert Refund.all_objects.count() == 1

    def test_second_refund_is_refused(self, client, api, shop):
        payment = paid(client, shop)
        login(api, shop.owner)
        api.post(refund_url(shop, payment), {"method": "manual", "reason": "x"}, format="json")
        again = api.post(
            refund_url(shop, payment), {"method": "manual", "reason": "x"}, format="json"
        )
        assert again.json()["error"]["code"] == "not_refundable"

    def test_cashier_cannot_refund(self, client, api, shop, make_user, add_member):
        payment = paid(client, shop)
        cashier = make_user()
        add_member(shop.business, cashier, BusinessMember.Role.CASHIER)
        login(api, cashier)
        response = api.post(
            refund_url(shop, payment), {"method": "manual", "reason": "x"}, format="json"
        )
        assert response.status_code == 403


class TestPaymentList:
    def test_list_masks_numbers_and_filters(self, client, api, shop):
        paid(client, shop)
        start(client, shop, msisdn="0754999888")
        login(api, shop.owner)
        url = f"/api/v1/businesses/{shop.business.id}/payments"
        rows = api.get(url).json()["results"]
        assert {row["msisdn"] for row in rows} == {"***456", "***888"}
        assert [r["status"] for r in api.get(url, {"status": "successful"}).json()["results"]] == [
            "successful"
        ]

    def test_detail_shows_events(self, client, api, shop):
        payment = paid(client, shop)
        login(api, shop.owner)
        body = api.get(f"/api/v1/businesses/{shop.business.id}/payments/{payment.id}").json()
        assert [e["kind"] for e in body["events"]][:2] == ["start", "callback"]
        assert body["voucher_code"] == payment.voucher.code

    def test_cashier_cannot_see_payments(self, api, shop, make_user, add_member):
        cashier = make_user()
        add_member(shop.business, cashier, BusinessMember.Role.CASHIER)
        login(api, cashier)
        assert api.get(f"/api/v1/businesses/{shop.business.id}/payments").status_code == 403


class TestMerchantAccount:
    def test_owner_saves_credentials_encrypted_and_verifies(self, api, hotspot):
        login(api, hotspot.owner)
        url = f"/api/v1/businesses/{hotspot.business.id}/merchant-account"
        assert api.get(url).status_code == 404
        response = api.put(
            url,
            {"provider": "fake", "external_merchant_id": "M-1", "credentials": {"key": "s3cret"}},
            format="json",
        )
        assert response.status_code == 200
        assert "credentials" not in response.json() and response.json()["status"] == "pending"
        merchant = MerchantAccount.objects.for_business(hotspot.business).get()
        assert "s3cret" not in merchant.credentials_enc
        assert crypto.decrypt(merchant.credentials_enc, context=f"merchant:{merchant.pk}") == (
            '{"key": "s3cret"}'
        )
        verified = api.post(f"{url}/verify")
        assert verified.json()["status"] == "verified"

    def test_rejected_merchant_id_stays_pending(self, api, hotspot):
        login(api, hotspot.owner)
        url = f"/api/v1/businesses/{hotspot.business.id}/merchant-account"
        api.put(
            url,
            {"provider": "fake", "external_merchant_id": "bad-1", "credentials": {}},
            format="json",
        )
        response = api.post(f"{url}/verify")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "merchant_not_verified"

    def test_unknown_provider(self, api, hotspot):
        login(api, hotspot.owner)
        response = api.put(
            f"/api/v1/businesses/{hotspot.business.id}/merchant-account",
            {"provider": "mpesa-direct", "external_merchant_id": "1", "credentials": {}},
            format="json",
        )
        assert response.json()["error"]["code"] == "unknown_provider"

    def test_manager_cannot_see_merchant_account(self, api, hotspot, make_user, add_member):
        manager = make_user()
        add_member(hotspot.business, manager, BusinessMember.Role.MANAGER)
        login(api, manager)
        url = f"/api/v1/businesses/{hotspot.business.id}/merchant-account"
        assert api.get(url).status_code == 403


class TestReconciliation:
    def _report(self, day, lines):
        FakeProvider.report_overrides = {day.isoformat(): lines}

    def test_matched_day_closes_by_itself(self, client, shop):
        payment = paid(client, shop)
        day = timezone.localdate()
        self._report(day, [ReportLine(payment.reference, ProviderStatus.SUCCESSFUL, 1000)])
        (run,) = reconciliation.reconcile_day(day)
        assert run.status == "closed" and run.matched == 1 and run.flagged == 0
        assert run.report_total_tzs == run.our_total_tzs == 1000

    def test_every_difference_is_flagged(self, client, shop):
        matched = paid(client, shop, "0754000001")
        missing = paid(client, shop, "0754000002")
        wrong_amount = paid(client, shop, "0754000003")
        body = start(client, shop, msisdn="0754000004").json()  # paid but never told
        day = timezone.localdate()
        self._report(
            day,
            [
                ReportLine(matched.reference, ProviderStatus.SUCCESSFUL, 1000),
                ReportLine(wrong_amount.reference, ProviderStatus.SUCCESSFUL, 900),
                ReportLine(body["reference"], ProviderStatus.SUCCESSFUL, 1000),
                ReportLine("SHSOMEONEELSE", ProviderStatus.SUCCESSFUL, 500),
            ],
        )
        (run,) = reconciliation.reconcile_day(day)
        cases = dict(run.items.values_list("reference", "case"))
        assert cases == {
            missing.reference: "missing_at_provider",
            wrong_amount.reference: "amount_mismatch",
            body["reference"]: "recovered",
            "SHSOMEONEELSE": "unknown_reference",
        }
        recovered = Payment.all_objects.get(reference=body["reference"])
        assert recovered.status == "successful" and recovered.confirmed_by == "reconciliation"
        assert Payment.all_objects.get(pk=missing.pk).needs_review
        assert run.status == "open" and run.matched == 1

        again = reconciliation.reconcile_day(day)[0]
        assert again.pk == run.pk and again.items.count() == 4

    def test_admin_resolves_flags_and_closes_the_day(self, client, shop, super_admin_client):
        payment = paid(client, shop)
        day = timezone.localdate()
        self._report(day, [])
        reconciliation.reconcile_day(day)
        runs = super_admin_client.get(f"/api/v1/admin/reconciliation/{day}").json()
        (item,) = runs[0]["items"]
        assert item["case"] == "missing_at_provider"
        response = super_admin_client.post(
            f"/api/v1/admin/reconciliation/items/{item['id']}/resolve",
            {"note": "Aggregator confirmed by email"},
            format="json",
        )
        assert response.json()["status"] == "resolved"
        run = ReconciliationRun.all_objects.get()
        assert run.status == "closed" and run.closed_by == super_admin_client.user
        assert not Payment.all_objects.get(pk=payment.pk).needs_review

    def test_report_unavailable_marks_error_and_can_rerun(self, client, shop, super_admin_client):
        paid(client, shop)
        day = timezone.localdate() - timedelta(days=1)
        (run,) = reconciliation.reconcile_day(day)
        assert run.status == "error"
        self._report(day, [])
        response = super_admin_client.post(f"/api/v1/admin/reconciliation/{day}")
        assert response.json()[0]["status"] == "closed"

    def test_reconciliation_is_admin_only(self, api, shop):
        login(api, shop.owner, mfa=True)
        assert api.get(f"/api/v1/admin/reconciliation/{timezone.localdate()}").status_code == 403

    def test_bad_date(self, super_admin_client):
        response = super_admin_client.get("/api/v1/admin/reconciliation/yesterday")
        assert response.status_code == 400
        assert ReconciliationItem.objects.count() == 0


class TestAdminTransactions:
    def test_lists_every_business(self, client, shop, super_admin_client):
        paid(client, shop)
        rows = super_admin_client.get("/api/v1/admin/transactions").json()["results"]
        assert rows[0]["business_name"] == shop.business.name

    def test_business_filter_must_be_uuid(self, super_admin_client):
        response = super_admin_client.get("/api/v1/admin/transactions?business_id=x")
        assert response.status_code == 400
