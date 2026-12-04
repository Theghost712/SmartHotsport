"""Delivery backends. A real SMS gateway backend is added with the SMS provider (phase 3)."""

import logging
import uuid

from django.conf import settings

from apps.core.phone import mask_phone

logger = logging.getLogger(__name__)


class DeliveryError(Exception):
    """Raised by a backend when a message could not be delivered; the outbox retries."""


class BaseBackend:
    def send(self, *, channel: str, recipient: str, body: str) -> str:
        """Send one message and return the provider's message ID."""
        raise NotImplementedError


class ConsoleBackend(BaseBackend):
    """Development backend: writes messages to the log instead of sending them."""

    def send(self, *, channel: str, recipient: str, body: str) -> str:
        shown = recipient if channel == "email" else mask_phone(recipient)
        extra = {"channel": channel, "recipient": shown}
        if settings.DEBUG:
            extra["body"] = body  # Shows one-time codes locally; never enabled in production.
        logger.info("outbox_console_send", extra=extra)
        return f"console-{uuid.uuid4().hex}"


class LocMemBackend(BaseBackend):
    """Test backend: keeps sent messages in memory."""

    sent: list[dict] = []

    def send(self, *, channel: str, recipient: str, body: str) -> str:
        message_id = f"locmem-{uuid.uuid4().hex}"
        LocMemBackend.sent.append(
            {"channel": channel, "recipient": recipient, "body": body, "id": message_id}
        )
        return message_id
