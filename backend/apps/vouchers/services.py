"""Voucher generation, status changes and remaining usage (SRS 3.6, SDD 5.2)."""

import secrets
from contextlib import contextmanager
from datetime import timedelta

from django.db import IntegrityError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.catalog.models import Package
from apps.core.exceptions import ServiceError

from .models import Voucher, VoucherBatch

# FR-144: no look-alike characters (0, O, 1, I, L).
ALPHABET = "23456789ABCDEFGHJKMNPQRSTUVWXYZ"
CODE_LENGTH = 10
MAX_BATCH = 5000
_CHUNK = 500


def generate_code() -> str:
    return "".join(secrets.choice(ALPHABET) for _ in range(CODE_LENGTH))


def normalize_code(raw: str) -> str:
    """What a customer typed, as stored: upper case, no spaces or dashes."""
    return "".join(ch for ch in (raw or "").upper() if ch not in " -\t")


def format_code(code: str) -> str:
    """Printed form, in two groups for easier reading: ``ABCDE FGHJK``."""
    half = len(code) // 2
    return f"{code[:half]} {code[half:]}"


@contextmanager
def event_context(reason: str, actor=None):
    """Name the reason and actor the status trigger writes to ``voucher_events``.

    Must run inside a transaction: the settings are local to it.
    """
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT set_config('smarthotspot.event_reason', %s, true),"
            " set_config('smarthotspot.actor_id', %s, true)",
            [reason, str(actor.pk) if actor is not None else ""],
        )
    try:
        yield
    finally:
        if not connection.needs_rollback:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT set_config('smarthotspot.event_reason', '', true),"
                    " set_config('smarthotspot.actor_id', '', true)"
                )


def _unique_codes(count: int) -> list[str]:
    codes: set[str] = set()
    while len(codes) < count:
        codes.add(generate_code())
    taken = set(Voucher.all_objects.filter(code__in=codes).values_list("code", flat=True))
    while taken:
        codes -= taken
        fresh = set()
        while len(fresh) < len(taken):
            candidate = generate_code()
            if candidate not in codes:
                fresh.add(candidate)
        codes |= fresh
        taken = set(Voucher.all_objects.filter(code__in=fresh).values_list("code", flat=True))
    return list(codes)


def new_vouchers(
    *,
    business,
    package: Package,
    count: int,
    status: str = Voucher.Status.AVAILABLE,
    channel: str | None = None,
    batch: VoucherBatch | None = None,
    created_by=None,
    sold_at=None,
    reason: str = "created",
) -> list[Voucher]:
    """Create vouchers with the package's current terms (FR-143). Caller holds a transaction."""
    now = timezone.now()
    terms = package.terms()
    deadline = now + timedelta(days=package.activation_deadline_days)
    created: list[Voucher] = []
    with event_context(reason, created_by):
        for start in range(0, count, _CHUNK):
            size = min(_CHUNK, count - start)
            for attempt in range(3):
                rows = [
                    Voucher(
                        business=business,
                        package=package,
                        batch=batch,
                        code=code,
                        status=status,
                        channel=channel,
                        terms=terms,
                        sold_at=sold_at,
                        activation_deadline_at=deadline,
                        created_by=created_by,
                    )
                    for code in _unique_codes(size)
                ]
                try:
                    with transaction.atomic():
                        created.extend(Voucher.all_objects.bulk_create(rows))
                    break
                except IntegrityError:
                    if attempt == 2:
                        raise
    return created


def _usable_package(business, package_id) -> Package:
    package = Package.objects.for_business(business).filter(pk=package_id).first()
    if package is None:
        raise ServiceError("not_found", "Package not found.", status_code=404)
    if package.status != Package.Status.ACTIVE:
        raise ServiceError(
            "package_inactive", "Vouchers can only be made for an active package.", status_code=409
        )
    return package


@transaction.atomic
def create_batch(*, actor, business, package_id, quantity: int, note="", request=None):
    if not 1 <= quantity <= MAX_BATCH:
        raise ServiceError(
            "invalid_quantity", f"A batch holds 1 to {MAX_BATCH} vouchers.", status_code=400
        )
    package = _usable_package(business, package_id)
    batch = VoucherBatch.objects.create(
        business=business, package=package, quantity=quantity, note=note, created_by=actor
    )
    new_vouchers(
        business=business,
        package=package,
        count=quantity,
        batch=batch,
        created_by=actor,
        reason="batch_generated",
    )
    audit.record(
        "voucher_batch.created",
        actor=actor,
        business=business,
        obj=batch,
        request=request,
        details={"quantity": quantity, "package_id": str(package.id)},
    )
    return batch


def get_voucher(business, voucher_id) -> Voucher:
    voucher = (
        Voucher.objects.for_business(business)
        .select_related("package")
        .filter(pk=voucher_id)
        .first()
    )
    if voucher is None:
        raise ServiceError("not_found", "Voucher not found.", status_code=404)
    return voucher


def change_status(voucher: Voucher, to_status: str, *, reason: str, actor=None, **fields):
    """Move a voucher to a new status; the database rejects illegal moves (FR-147)."""
    voucher.status = to_status
    for name, value in fields.items():
        setattr(voucher, name, value)
    try:
        with transaction.atomic(), event_context(reason, actor), transaction.atomic():
            voucher.save(update_fields=["status", "updated_at", *fields])
    except IntegrityError as exc:
        raise ServiceError(
            "invalid_transition",
            "This voucher cannot be changed that way.",
            status_code=409,
        ) from exc
    voucher.refresh_from_db(fields=["status", "status_before_suspension"])
    return voucher


@transaction.atomic
def suspend(*, actor, voucher: Voucher, reason: str, request=None) -> Voucher:
    locked = Voucher.all_objects.select_for_update().get(pk=voucher.pk)
    if locked.status == Voucher.Status.SUSPENDED:
        return locked
    change_status(locked, Voucher.Status.SUSPENDED, reason="suspended", actor=actor)
    audit.record(
        "voucher.suspended",
        actor=actor,
        business=locked.business,
        obj=locked,
        request=request,
        details={"reason": reason},
    )
    transaction.on_commit(lambda: _disconnect_voucher(locked.pk, "Admin-Reset"))
    return locked


@transaction.atomic
def restore(*, actor, voucher: Voucher, request=None) -> Voucher:
    locked = Voucher.all_objects.select_for_update().get(pk=voucher.pk)
    if locked.status != Voucher.Status.SUSPENDED:
        raise ServiceError("not_suspended", "This voucher is not suspended.", status_code=409)
    change_status(locked, locked.status_before_suspension, reason="restored", actor=actor)
    audit.record(
        "voucher.restored", actor=actor, business=locked.business, obj=locked, request=request
    )
    return locked


def _disconnect_voucher(voucher_id, cause: str) -> None:
    from apps.radius import sessions

    sessions.disconnect_voucher_sessions(voucher_id, cause=cause)


def remaining(voucher: Voucher) -> dict:
    """Time and data left, computed by the same SQL functions RADIUS uses."""
    with connection.cursor() as cursor:
        cursor.execute(
            "SELECT voucher_seconds_left(v), voucher_bytes_left(v) FROM vouchers v WHERE v.id = %s",
            [voucher.pk],
        )
        seconds_left, bytes_left = cursor.fetchone()
    return {"seconds_left": seconds_left, "bytes_left": bytes_left}


@transaction.atomic
def create_single(*, actor, business, package_id, request=None) -> Voucher:
    """One voucher for printing or handing out (FR-047); sold at first login."""
    package = _usable_package(business, package_id)
    (voucher,) = new_vouchers(
        business=business, package=package, count=1, created_by=actor, reason="generated"
    )
    audit.record("voucher.created", actor=actor, business=business, obj=voucher, request=request)
    return voucher


def expire_vouchers() -> int:
    """Mark vouchers past their activation deadline or validity as Expired (SDD 11.1)."""
    now = timezone.now()
    due = list(
        Voucher.all_objects.filter(
            status__in=[Voucher.Status.AVAILABLE, Voucher.Status.ALLOCATED, Voucher.Status.SOLD],
            first_login_at__isnull=True,
            activation_deadline_at__lte=now,
        ).values_list("id", flat=True)[:5000]
    ) + list(
        Voucher.all_objects.filter(status=Voucher.Status.ACTIVE, expires_at__lte=now).values_list(
            "id", flat=True
        )[:5000]
    )
    expired = 0
    for voucher_id in due:
        with transaction.atomic():
            voucher = (
                Voucher.all_objects.select_for_update(skip_locked=True)
                .filter(pk=voucher_id)
                .first()
            )
            if voucher is None or voucher.status not in (
                Voucher.Status.AVAILABLE,
                Voucher.Status.ALLOCATED,
                Voucher.Status.SOLD,
                Voucher.Status.ACTIVE,
            ):
                continue
            change_status(voucher, Voucher.Status.EXPIRED, reason="expired")
            expired += 1
    return expired
