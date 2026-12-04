"""Payment provider registry (SDD 8.5). Settings name the adapters that are switched on."""

from django.conf import settings
from django.utils.module_loading import import_string

from .base import PaymentProvider, ProviderError, ProviderStatus, SignatureError

_cache: dict[str, PaymentProvider] = {}


def available() -> list[str]:
    return list(settings.PAYMENT_PROVIDERS)


def get_provider(name: str) -> PaymentProvider:
    if name not in settings.PAYMENT_PROVIDERS:
        raise ProviderError(f"Payment provider {name!r} is not enabled")
    if name not in _cache:
        _cache[name] = import_string(settings.PAYMENT_PROVIDERS[name])()
    return _cache[name]


__all__ = [
    "PaymentProvider",
    "ProviderError",
    "ProviderStatus",
    "SignatureError",
    "available",
    "get_provider",
]
