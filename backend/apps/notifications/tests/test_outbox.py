import pytest
from django.utils import timezone

from apps.notifications import services
from apps.notifications.backends import DeliveryError, LocMemBackend
from apps.notifications.models import OutboxMessage

pytestmark = pytest.mark.django_db


class FailingBackend:
    def send(self, **kwargs):
        raise DeliveryError("gateway down")


def test_message_is_delivered_after_commit(django_capture_on_commit_callbacks):
    with django_capture_on_commit_callbacks(execute=True):
        services.queue_message(
            channel="sms", recipient="+255754000001", body="Habari", idempotency_key="k1"
        )
    message = OutboxMessage.objects.get(idempotency_key="k1")
    assert message.status == OutboxMessage.Status.SENT
    assert message.provider_message_id.startswith("locmem-")
    assert LocMemBackend.sent[-1]["body"] == "Habari"


def test_body_is_encrypted_at_rest():
    services.queue_message(
        channel="sms", recipient="+255754000001", body="code 123456", idempotency_key="k2"
    )
    stored = OutboxMessage.objects.get(idempotency_key="k2").body_enc
    assert "123456" not in stored


def test_same_idempotency_key_queues_once():
    first = services.queue_message(
        channel="sms", recipient="+255754000001", body="a", idempotency_key="k3"
    )
    second = services.queue_message(
        channel="sms", recipient="+255754000001", body="a", idempotency_key="k3"
    )
    assert first.id == second.id
    assert OutboxMessage.objects.filter(idempotency_key="k3").count() == 1


def test_delivery_is_not_repeated():
    message = services.queue_message(
        channel="sms", recipient="+255754000001", body="once", idempotency_key="k4"
    )
    services.deliver(message.id)
    services.deliver(message.id)
    assert [m["body"] for m in LocMemBackend.sent].count("once") == 1


def test_failure_schedules_retry_then_gives_up(settings, monkeypatch):
    message = services.queue_message(
        channel="sms", recipient="+255754000001", body="x", idempotency_key="k5"
    )
    monkeypatch.setattr(services, "_backend", lambda: FailingBackend())
    for attempt in range(1, len(services.RETRY_DELAYS) + 1):
        OutboxMessage.objects.filter(pk=message.pk).update(next_attempt_at=timezone.now())
        services.deliver_due()
        message.refresh_from_db()
        assert message.status == OutboxMessage.Status.PENDING
        assert message.attempts == attempt
        assert message.next_attempt_at > timezone.now()
    OutboxMessage.objects.filter(pk=message.pk).update(next_attempt_at=timezone.now())
    services.deliver_due()
    message.refresh_from_db()
    assert message.status == OutboxMessage.Status.FAILED
    assert message.last_error == "gateway down"
