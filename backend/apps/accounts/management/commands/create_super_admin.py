import getpass
import os

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User
from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.core.phone import normalize_phone


class Command(BaseCommand):
    help = (
        "Create a Super Administrator. The password is read from the "
        "SMARTHOTSPOT_ADMIN_PASSWORD environment variable or asked for interactively. "
        "The admin must set up two-factor before using admin features."
    )

    def add_arguments(self, parser):
        parser.add_argument("--phone", required=True)
        parser.add_argument("--full-name", required=True)
        parser.add_argument("--email", default=None)

    def handle(self, *args, phone, full_name, email, **options):
        try:
            phone = normalize_phone(phone)
        except ServiceError as exc:
            raise CommandError(exc.message) from exc
        if User.objects.filter(phone=phone).exists():
            raise CommandError("A user with this phone number already exists.")

        password = os.environ.get("SMARTHOTSPOT_ADMIN_PASSWORD") or getpass.getpass("Password: ")
        if len(password) < 12:
            raise CommandError("Use a password of at least 12 characters for an admin.")

        with transaction.atomic():
            user = User.objects.create_super_admin(
                phone, password, full_name=full_name, email=email
            )
            user.phone_verified_at = timezone.now()
            user.save(update_fields=["phone_verified_at"])
            audit.record("user.super_admin_created", actor=None, obj=user)
        self.stdout.write(self.style.SUCCESS(f"Super Administrator created: {user.id}"))
