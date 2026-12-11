"""Open, answer and close support tickets."""

from django.db import transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.notifications.services import notice, queue_message

from .models import Ticket, TicketMessage


@transaction.atomic
def open_ticket(*, actor, business, subject: str, body: str, request=None) -> Ticket:
    ticket = Ticket.objects.create(business=business, opened_by=actor, subject=subject[:160])
    TicketMessage.objects.create(ticket=ticket, author=actor, body=body)
    audit.record("ticket.opened", actor=actor, business=business, obj=ticket, request=request)
    return ticket


@transaction.atomic
def add_message(*, actor, ticket: Ticket, body: str, from_support: bool, request=None):
    if ticket.status == Ticket.Status.CLOSED and not from_support:
        ticket.closed_at = None  # a business writing again reopens it
    message = TicketMessage.objects.create(
        ticket=ticket, author=actor, body=body, from_support=from_support
    )
    ticket.status = Ticket.Status.ANSWERED if from_support else Ticket.Status.OPEN
    ticket.save(update_fields=["status", "closed_at", "updated_at"])
    if from_support:
        audit.record(
            "ticket.answered", actor=actor, business=ticket.business, obj=ticket, request=request
        )
        notice(
            ticket.business,
            code="ticket_answered",
            text=f"Support answered: {ticket.subject}",
            link="support",
        )
        queue_message(
            channel="sms",
            recipient=ticket.opened_by.phone,
            body=f"SmartHotspot support answered '{ticket.subject[:60]}'. See Support in the "
            "dashboard.",
            idempotency_key=f"ticket-answer:{message.pk}",
            business=ticket.business,
        )
    return message


def close(*, actor, ticket: Ticket, request=None) -> Ticket:
    if ticket.status == Ticket.Status.CLOSED:
        return ticket
    ticket.status = Ticket.Status.CLOSED
    ticket.closed_at = timezone.now()
    ticket.save(update_fields=["status", "closed_at", "updated_at"])
    audit.record(
        "ticket.closed", actor=actor, business=ticket.business, obj=ticket, request=request
    )
    return ticket


def get_for_business(business, ticket_id) -> Ticket:
    ticket = Ticket.objects.for_business(business).filter(pk=ticket_id).first()
    if ticket is None:
        raise ServiceError("not_found", "Ticket not found.", status_code=404)
    return ticket


def get_any(ticket_id) -> Ticket:
    ticket = Ticket.all_objects.select_related("business", "opened_by").filter(pk=ticket_id).first()
    if ticket is None:
        raise ServiceError("not_found", "Ticket not found.", status_code=404)
    return ticket
