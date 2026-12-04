import itertools

import pyotp
import pytest
from django.core.cache import cache
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import TotpDevice, User
from apps.core import crypto
from apps.notifications.backends import LocMemBackend
from apps.tenancy.models import Business, BusinessMember

_phone_numbers = itertools.count(100000)
PASSWORD = "Correct-Horse-42"


@pytest.fixture(autouse=True)
def _clean_state():
    cache.clear()
    LocMemBackend.sent.clear()
    yield
    cache.clear()
    LocMemBackend.sent.clear()


@pytest.fixture
def api():
    return APIClient()


def next_phone() -> str:
    # Valid Tanzanian mobile numbers: +255 7XX XXX XXX
    return f"+255754{next(_phone_numbers):06d}"


@pytest.fixture
def make_user(db):
    def _make(*, verified=True, platform_role=User.PlatformRole.NONE, password=PASSWORD, **extra):
        user = User.objects.create_user(
            extra.pop("phone", None) or next_phone(),
            password,
            full_name=extra.pop("full_name", "Test User"),
            platform_role=platform_role,
            **extra,
        )
        if verified:
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
        return user

    return _make


@pytest.fixture
def make_business(db, make_user):
    def _make(*, owner=None, status=Business.Status.ACTIVE, name="Mama Ntilie WiFi"):
        owner = owner or make_user()
        business = Business.objects.create(
            name=name,
            slug=f"biz-{next(_phone_numbers)}",
            status=status,
            phone=owner.phone,
            dpa_accepted_at=timezone.now(),
            approved_at=timezone.now() if status != Business.Status.PENDING else None,
        )
        BusinessMember.objects.create(business=business, user=owner, role=BusinessMember.Role.OWNER)
        return business

    return _make


@pytest.fixture
def add_member():
    def _add(business, user, role):
        return BusinessMember.objects.create(business=business, user=user, role=role)

    return _add


def enable_totp(user) -> pyotp.TOTP:
    secret = pyotp.random_base32()
    TotpDevice.objects.create(
        user=user,
        secret_enc=crypto.encrypt(secret, context=f"totp:{user.id}"),
        confirmed_at=timezone.now(),
    )
    return pyotp.TOTP(secret)


def login(client: APIClient, user, *, mfa: bool = False) -> APIClient:
    client.force_login(user)
    if mfa:
        session = client.session
        session["mfa_verified"] = True
        session.save()
    return client


@pytest.fixture
def super_admin_client(make_user):
    admin = make_user(platform_role=User.PlatformRole.SUPER_ADMIN)
    client = APIClient()
    login(client, admin, mfa=True)
    client.user = admin
    return client


def sent_codes(phone: str) -> list[str]:
    """Six-digit codes queued by SMS to ``phone``, oldest first.

    Reads the outbox rather than the delivery backend: delivery runs after the
    transaction commits, and each test runs inside a transaction that never commits.
    """
    import re

    from apps.notifications.models import OutboxMessage

    codes = []
    for message in OutboxMessage.objects.filter(recipient=phone, channel="sms").order_by(
        "created_at"
    ):
        body = crypto.decrypt(message.body_enc, context=f"outbox:{message.id}")
        match = re.search(r"\b(\d{6})\b", body)
        if match:
            codes.append(match.group(1))
    return codes
