"""Print the callback URL a business registers in the AzamPay portal (docs/adr/0002).

python manage.py azampay_callback_url <business id>
"""

from django.conf import settings
from django.core.management.base import BaseCommand, CommandError

from apps.payments.models import MerchantAccount
from apps.payments.providers import ProviderError
from apps.payments.providers.azampay import NAME, callback_url


class Command(BaseCommand):
    help = "Print a business's AzamPay callback URL."

    def add_arguments(self, parser):
        parser.add_argument("business_id")

    def handle(self, *args, business_id, **options):
        if NAME not in settings.PAYMENT_PROVIDERS:
            raise CommandError("AzamPay is not enabled here (PAYMENT_PROVIDERS).")
        merchant = MerchantAccount.all_objects.filter(business_id=business_id).first()
        if merchant is None:
            raise CommandError("That business has no merchant account yet.")
        if merchant.provider != NAME:
            raise CommandError(f"That business uses {merchant.provider!r}, not AzamPay.")
        try:
            self.stdout.write(callback_url(merchant))
        except ProviderError as exc:
            raise CommandError(str(exc)) from exc
