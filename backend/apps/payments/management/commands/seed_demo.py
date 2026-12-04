"""Fill a development database with a demo business (never in production).

    python manage.py seed_demo

Creates a super admin and an owner, the example packages from SRS 3.5, a location with
an online router (fake driver), a verified fake merchant account, a printed batch, a
few online sales and the proposed plans. Running it twice changes nothing.
"""

from datetime import timedelta

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.catalog.models import Package, PackageLocation
from apps.devices.addressing import address_for, next_host_index
from apps.devices.models import NetworkDevice
from apps.locations.models import Location
from apps.payments import services as payments
from apps.payments.models import MerchantAccount, Payment
from apps.subscriptions.models import Plan, Subscription
from apps.tenancy.models import Business, BusinessMember
from apps.vouchers.models import VoucherBatch
from apps.vouchers.services import new_vouchers

ADMIN_PHONE, ADMIN_PASSWORD = "+255700000000", "Demo-Admin-2026"
OWNER_PHONE, OWNER_PASSWORD = "+255700000001", "Demo-Owner-2026"
CASHIER_PHONE, CASHIER_PASSWORD = "+255700000002", "Demo-Cashier-2026"
HOUR, DAY = 3600, 86400
GB = 1024**3
PACKAGES = [
    # name, price, usage, counting, validity, data
    ("Basic", 500, HOUR, "elapsed", HOUR, None),
    ("Standard", 1000, 3 * HOUR, "connected", DAY, None),
    ("Daily", 2000, DAY, "elapsed", DAY, None),
    ("Weekly", 5000, 7 * DAY, "elapsed", 7 * DAY, 10 * GB),
    ("Monthly", 20000, 30 * DAY, "elapsed", 30 * DAY, 50 * GB),
]
PLANS = [
    ("Starter", 30000, 1, 2, 500),
    ("Business", 60000, 5, 10, 1500),
    ("Pro", 120000, None, None, 3000),
]


class Command(BaseCommand):
    help = "Create demo data for local development and demonstrations."

    def _user(self, phone, password, name, **extra):
        user = User.objects.filter(phone=phone).first()
        if user is None:
            user = User.objects.create_user(phone, password, full_name=name, **extra)
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
        return user

    @transaction.atomic
    def handle(self, *args, **options):
        if settings.IS_PRODUCTION:
            raise CommandError("seed_demo never runs in production.")
        if "fake" not in settings.PAYMENT_PROVIDERS:
            raise CommandError("Enable the fake payment provider first (PAYMENT_PROVIDERS).")
        admin = self._user(ADMIN_PHONE, ADMIN_PASSWORD, "Demo Admin", platform_role="super_admin")
        owner = self._user(OWNER_PHONE, OWNER_PASSWORD, "Asha Mwakyusa")
        cashier = self._user(CASHIER_PHONE, CASHIER_PASSWORD, "Juma Said")
        business = Business.objects.filter(slug="demo-mama-ntilie-wifi").first()
        if business:
            self.stdout.write("Demo data already present.")
            return self._print()
        now = timezone.now()
        business = Business.objects.create(
            name="Mama Ntilie WiFi",
            slug="demo-mama-ntilie-wifi",
            status=Business.Status.ACTIVE,
            phone=OWNER_PHONE,
            email="owner@example.com",
            dpa_accepted_at=now,
            approved_at=now,
            approved_by=admin,
        )
        BusinessMember.objects.create(business=business, user=owner, role="owner")
        BusinessMember.objects.create(business=business, user=cashier, role="cashier")
        location = Location.objects.create(
            business=business, name="Mwenge Stand", address="Mwenge, Dar es Salaam"
        )
        Location.objects.create(
            business=business, name="Sinza Kijiweni", address="Sinza, Dar es Salaam"
        )
        index = next_host_index()
        NetworkDevice.objects.create(
            business=business,
            location=location,
            name="Mwenge hAP ax2",
            status="online",
            host_index=index,
            tunnel_ip=address_for(index, 1),
            tunnel_ip_secondary=address_for(index, 2),
            wg_public_key="D" * 43 + "=",
            last_seen_at=now,
        )
        packages = []
        for name, price, usage, counting, validity, data in PACKAGES:
            package = Package.objects.create(
                business=business,
                name=name,
                price_tzs=price,
                usage_seconds=usage,
                time_counting=counting,
                validity_seconds=validity,
                data_limit_bytes=data,
                download_kbps=4096,
                upload_kbps=1024,
                device_limit=1,
            )
            PackageLocation.objects.create(business=business, package=package, location=location)
            packages.append(package)
        batch = VoucherBatch.objects.create(
            business=business,
            package=packages[1],
            quantity=24,
            note="Demo batch",
            created_by=cashier,
        )
        new_vouchers(
            business=business,
            package=packages[1],
            count=24,
            batch=batch,
            created_by=cashier,
            reason="generated",
        )
        MerchantAccount.objects.create(
            business=business,
            provider="fake",
            external_merchant_id="DEMO-001",
            credentials_enc="",
            status="verified",
            verified_at=now,
        )
        for i, package in enumerate(packages[:3] * 2):
            payment = Payment.objects.create(
                business=business,
                reference=f"SHDEMO{i:06d}",
                provider="fake",
                msisdn=f"+25575400{i:04d}",
                amount_tzs=package.price_tzs,
                package=package,
                location=location,
                status="pending",
                portal_token_hash=payments.token_hash(f"demo-{i}"),
                expires_at=now + timedelta(minutes=5),
            )
            payments.apply_success(payment.pk, source="demo", amount_tzs=package.price_tzs)
        for name, price, locations, devices, sms in PLANS:
            Plan.objects.get_or_create(
                name=name,
                defaults={
                    "price_tzs_month": price,
                    "max_locations": locations,
                    "max_devices": devices,
                    "sms_included_month": sms,
                },
            )
        Subscription.objects.create(
            business=business,
            plan=Plan.objects.get(name="Starter"),
            period_end=now + timedelta(days=30),
            grace_end=now + timedelta(days=37),
        )
        self._print()

    def _print(self):
        self.stdout.write(
            "Demo logins (development only):\n"
            f"  super admin  {ADMIN_PHONE}  {ADMIN_PASSWORD}  (two-factor set-up required)\n"
            f"  owner        {OWNER_PHONE}  {OWNER_PASSWORD}\n"
            f"  cashier      {CASHIER_PHONE}  {CASHIER_PASSWORD}"
        )
