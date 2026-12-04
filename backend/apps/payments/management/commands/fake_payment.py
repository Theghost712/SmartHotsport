"""Approve or decline a payment made with the fake provider (demos and the lab).

python manage.py fake_payment SH4K7P2QW9XZ approve
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.payments import services
from apps.payments.providers.fake import FakeProvider


class Command(BaseCommand):
    help = "Settle a fake-provider payment and send its signed callback."

    def add_arguments(self, parser):
        parser.add_argument("reference")
        parser.add_argument("outcome", choices=["approve", "decline"])

    def handle(self, *args, reference, outcome, **options):
        if "fake" not in settings.PAYMENT_PROVIDERS:
            raise CommandError("The fake provider is not enabled here.")
        if FakeProvider.state(reference) is None:
            raise CommandError(f"No fake payment with reference {reference}.")
        status = "successful" if outcome == "approve" else "failed"
        FakeProvider.settle(reference, status)
        body, headers = FakeProvider.callback(reference, status)
        result = services.handle_callback("fake", headers=headers, body=body)
        self.stdout.write(f"{reference}: {status}, callback {result}")
