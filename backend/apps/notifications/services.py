"""Queue and deliver outgoing messages through the outbox (SDD 11.1, 11.2).

A message is handed to a Celery worker once the queuing transaction commits, and a
scheduled job (``deliver_due``) retries anything still pending. Both are safe to run
concurrently because rows are claimed with ``FOR UPDATE SKIP LOCKED``.
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import IntegrityError, transaction
from django.utils import timezone
from django.utils.module_loading import import_string

from apps.core import crypto

from .backends import DeliveryError
from .models import OutboxMessage

logger = logging.getLogger(__name__)

# Delay before each retry: 30 s, 2 min, 10 min, 1 h, then the message is marked failed.
RETRY_DELAYS = [
    timedelta(seconds=30),
    timedelta(minutes=2),
    timedelta(minutes=10),
    timedelta(hours=1),
]


def _body_context(message_id) -> str:
    return f"outbox:{message_id}"


def _backend():
    return import_string(settings.NOTIFICATIONS_BACKEND)()


def queue_message(
    *, channel: str, recipient: str, body: str, idempotency_key: str, business=None
) -> OutboxMessage:
    """Queue a message once per idempotency key; repeat calls return the existing row."""
    existing = OutboxMessage.objects.filter(idempotency_key=idempotency_key).first()
    if existing:
        return existing
    message = OutboxMessage(
        channel=channel,
        recipient=recipient,
        business=business,
        idempotency_key=idempotency_key,
        next_attempt_at=timezone.now(),
    )
    message.body_enc = crypto.encrypt(body, context=_body_context(message.id))
    try:
        with transaction.atomic():
            message.save(force_insert=True)
    except IntegrityError:
        # A concurrent call queued the same key first.
        return OutboxMessage.objects.get(idempotency_key=idempotency_key)
    transaction.on_commit(lambda: _enqueue(message.id))
    return message


def _enqueue(message_id) -> None:
    from .tasks import deliver_message

    try:
        deliver_message.delay(str(message_id))
    except Exception:  # broker down: the scheduled deliver_due job picks it up
        logger.warning("outbox_enqueue_failed", extra={"message_id": str(message_id)})


def deliver(message_id) -> None:
    """Try to send one message now. Safe to call more than once."""
    with transaction.atomic():
        message = (
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(pk=message_id, status=OutboxMessage.Status.PENDING)
            .first()
        )
        if message is None:
            return  # Already sent, failed, or being sent by another worker.
        _attempt(message)


def deliver_due(limit: int = 100) -> int:
    """Send every pending message whose retry time has come. Returns how many were tried."""
    tried = 0
    with transaction.atomic():
        due = list(
            OutboxMessage.objects.select_for_update(skip_locked=True)
            .filter(status=OutboxMessage.Status.PENDING, next_attempt_at__lte=timezone.now())
            .order_by("next_attempt_at")[:limit]
        )
        for message in due:
            _attempt(message)
            tried += 1
    return tried


def _attempt(message: OutboxMessage) -> None:
    body = crypto.decrypt(message.body_enc, context=_body_context(message.id))
    message.attempts += 1
    try:
        provider_id = _backend().send(
            channel=message.channel, recipient=message.recipient, body=body
        )
    except DeliveryError as exc:
        message.last_error = str(exc)[:255]
        if message.attempts > len(RETRY_DELAYS):
            message.status = OutboxMessage.Status.FAILED
            logger.error(
                "outbox_failed",
                extra={"message_id": str(message.id), "attempts": message.attempts},
            )
        else:
            message.next_attempt_at = timezone.now() + RETRY_DELAYS[message.attempts - 1]
            logger.warning(
                "outbox_retry",
                extra={"message_id": str(message.id), "attempts": message.attempts},
            )
    else:
        message.status = OutboxMessage.Status.SENT
        message.sent_at = timezone.now()
        message.provider_message_id = provider_id
        message.last_error = ""
        if message.channel == OutboxMessage.Channel.SMS:
            _count_sms(message.business_id, message.sent_at)
    message.save(
        update_fields=[
            "attempts",
            "status",
            "sent_at",
            "provider_message_id",
            "last_error",
            "next_attempt_at",
        ]
    )


def _count_sms(business_id, sent_at) -> None:
    """Add one to the month's SMS count for the business (FR-167), race-free."""
    from django.db import connection

    month = timezone.localtime(sent_at).date().replace(day=1)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            INSERT INTO sms_usage (business_id, month, sent) VALUES (%s, %s, 1)
            ON CONFLICT ON CONSTRAINT sms_usage_once DO UPDATE SET sent = sms_usage.sent + 1
            """,
            [business_id, month],
        )


def sms_usage(business_id, months: int = 12) -> list[dict]:
    from .models import SmsUsage

    return [
        {"month": row.month.isoformat()[:7], "sent": row.sent}
        for row in SmsUsage.objects.filter(business_id=business_id).order_by("-month")[:months]
    ]


def notice(business, *, code: str, text: str, level: str = "info", link: str = ""):
    """Post an in-app notice to a business's dashboard (FR-123)."""
    from .models import Notice

    if business is None:
        return None
    return Notice.objects.create(
        business_id=getattr(business, "pk", business),
        code=code[:40],
        text=text[:300],
        level=level,
        link=link[:60],
    )
