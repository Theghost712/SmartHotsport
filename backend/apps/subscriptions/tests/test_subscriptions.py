"""Subscriptions: grace period, then online sales stop; sessions untouched (FR-126, FR-129)."""

from datetime import timedelta

import pytest
from django.test import override_settings
from django.utils import timezone

from apps.notifications.models import OutboxMessage
from apps.payments.models import MerchantAccount
from apps.payments.services import can_sell_online
from apps.subscriptions import services
from apps.subscriptions.models import Plan, Subscription
from conftest import login

pytestmark = pytest.mark.django_db


@pytest.fixture
def plan():
    return Plan.objects.create(name="Starter", price_tzs_month=30000)


@pytest.fixture
def seller(hotspot):
    MerchantAccount.objects.create(
        business=hotspot.business,
        provider="fake",
        external_merchant_id="M",
        credentials_enc="",
        status="verified",
        verified_at=timezone.now(),
    )
    return hotspot


def _subscribe(business, plan, ends_in):
    end = timezone.now() + ends_in
    return Subscription.objects.create(
        business=business, plan=plan, period_end=end, grace_end=end + timedelta(days=7)
    )


def test_selling_continues_through_grace_then_stops(seller, plan):
    sub = _subscribe(seller.business, plan, timedelta(days=-3))
    assert sub.state() == "grace" and can_sell_online(seller.business)
    Subscription.all_objects.filter(pk=sub.pk).update(
        period_end=timezone.now() - timedelta(days=8), grace_end=timezone.now() - timedelta(days=1)
    )
    assert not can_sell_online(seller.business)


def test_no_subscription_sells_unless_required(seller):
    assert can_sell_online(seller.business)
    with override_settings(SUBSCRIPTION_REQUIRED=True):
        assert not can_sell_online(seller.business)


def test_hourly_check_notifies_owner_once_per_stage(seller, plan):
    sub = _subscribe(seller.business, plan, timedelta(hours=-1))
    assert services.check_all() == {"grace": 1, "expired": 0}
    assert services.check_all() == {"grace": 0, "expired": 0}
    Subscription.all_objects.filter(pk=sub.pk).update(grace_end=timezone.now())
    assert services.check_all() == {"grace": 0, "expired": 1}
    texts = OutboxMessage.objects.filter(recipient=seller.owner.phone).count()
    assert texts == 2


def test_admin_sets_plan_and_owner_sees_it(seller, plan, super_admin_client, api):
    end = (timezone.now() + timedelta(days=30)).isoformat()
    response = super_admin_client.put(
        f"/api/v1/admin/businesses/{seller.business.id}/subscription",
        {"plan_id": str(plan.id), "period_end": end},
        format="json",
    )
    assert response.status_code == 200, response.json()
    assert response.json()["state"] == "active"
    login(api, seller.owner)
    body = api.get(f"/api/v1/businesses/{seller.business.id}/subscription").json()
    assert body["plan"]["name"] == "Starter" and body["state"] == "active"


def test_owner_without_plan_sees_none(hotspot, api):
    login(api, hotspot.owner)
    assert api.get(f"/api/v1/businesses/{hotspot.business.id}/subscription").json() == {
        "plan": None,
        "state": "none",
    }


def test_admin_creates_plans(super_admin_client):
    response = super_admin_client.post(
        "/api/v1/admin/plans",
        {"name": "Business", "price_tzs_month": 60000, "max_locations": 5},
        format="json",
    )
    assert response.status_code == 201
    assert [p["name"] for p in super_admin_client.get("/api/v1/admin/plans").json()] == ["Business"]
