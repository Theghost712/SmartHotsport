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


# --- Network and catalogue fixtures (phase 2) -------------------------------------


@pytest.fixture
def make_location():
    from apps.locations.models import Location

    def _make(business, *, name=None, status="active"):
        return Location.objects.create(
            business=business,
            name=name or f"Site {next(_phone_numbers)}",
            address="Mwenge, Dar es Salaam",
            status=status,
        )

    return _make


@pytest.fixture
def make_package():
    from apps.catalog.models import Package, PackageLocation

    def _make(business, *, locations=(), **overrides):
        values = {
            "name": "Standard",
            "price_tzs": 1000,
            "usage_seconds": 3 * 3600,
            "time_counting": "connected",
            "validity_seconds": 24 * 3600,
            "download_kbps": 2048,
            "upload_kbps": 1024,
            "device_limit": 1,
        }
        values.update(overrides)
        package = Package.objects.create(business=business, **values)
        for location in locations:
            PackageLocation.objects.create(business=business, package=package, location=location)
        return package

    return _make


@pytest.fixture
def make_device():
    from apps.devices.addressing import address_for, next_host_index
    from apps.devices.models import NetworkDevice

    def _make(business, location, *, status="online", name="Router 1"):
        index = next_host_index()
        return NetworkDevice.objects.create(
            business=business,
            location=location,
            name=name,
            status=status,
            host_index=index,
            tunnel_ip=address_for(index, 1),
            tunnel_ip_secondary=address_for(index, 2),
            wg_public_key="x" * 44,
        )

    return _make


@pytest.fixture
def make_voucher():
    from apps.vouchers.services import new_vouchers

    def _make(business, package, *, status="available", channel=None, count=1):
        vouchers = new_vouchers(
            business=business, package=package, count=count, status=status, channel=channel
        )
        return vouchers[0] if count == 1 else vouchers

    return _make


@pytest.fixture
def hotspot(make_business, make_location, make_package, make_device, make_voucher):
    """A business with one location, one router, one package offered there and a voucher."""

    class Hotspot:
        pass

    spot = Hotspot()
    spot.business = make_business()
    spot.owner = BusinessMember.objects.for_business(spot.business).get().user
    spot.location = make_location(spot.business)
    spot.device = make_device(spot.business, spot.location)
    spot.package = make_package(spot.business, locations=[spot.location])
    spot.voucher = make_voucher(spot.business, spot.package)
    return spot
