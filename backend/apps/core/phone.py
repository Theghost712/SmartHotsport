import phonenumbers
from django.conf import settings
from rest_framework import status

from .exceptions import ServiceError


def normalize_phone(raw: str) -> str:
    """Return the number in E.164 form (``+2557...``) or raise ``invalid_phone``.

    Numbers without a country code are read as Tanzanian.
    """
    try:
        parsed = phonenumbers.parse(raw or "", settings.SMARTHOTSPOT_DEFAULT_REGION)
    except phonenumbers.NumberParseException as exc:
        raise ServiceError(
            "invalid_phone", "Enter a valid phone number.", status_code=status.HTTP_400_BAD_REQUEST
        ) from exc
    if not phonenumbers.is_valid_number(parsed):
        raise ServiceError("invalid_phone", "Enter a valid phone number.")
    return phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)


def mask_phone(phone: str) -> str:
    """Keep only the last 3 digits, for logs (SDD 10.4)."""
    return f"***{phone[-3:]}" if phone else ""
