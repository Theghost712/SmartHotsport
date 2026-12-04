import pytest

from apps.core.exceptions import ServiceError
from apps.vouchers import services
from apps.vouchers.models import Voucher, VoucherEvent

pytestmark = pytest.mark.django_db


def test_codes_use_safe_alphabet_and_are_unique(hotspot, make_voucher):
    vouchers = make_voucher(hotspot.business, hotspot.package, count=300)
    codes = [v.code for v in vouchers]
    assert len(set(codes)) == 300
    assert all(len(code) == 10 and not set(code) & set("01OIL") for code in codes)


def test_terms_are_copied_at_creation(hotspot):
    hotspot.package.price_tzs = 9999
    hotspot.package.save()
    voucher = Voucher.all_objects.get(pk=hotspot.voucher.pk)
    assert voucher.terms["price_tzs"] == 1000


def test_creation_and_changes_are_recorded(hotspot):
    services.suspend(actor=hotspot.owner, voucher=hotspot.voucher, reason="Lost card")
    voucher = services.restore(actor=hotspot.owner, voucher=hotspot.voucher)
    assert voucher.status == "available"
    events = list(
        VoucherEvent.objects.filter(voucher=voucher)
        .order_by("created_at")
        .values_list("from_status", "to_status", "reason", "actor_id")
    )
    assert events == [
        ("", "available", "created", None),
        ("available", "suspended", "suspended", hotspot.owner.id),
        ("suspended", "available", "restored", hotspot.owner.id),
    ]


def test_illegal_transition_is_refused(hotspot):
    with pytest.raises(ServiceError) as info:
        services.change_status(hotspot.voucher, "used", reason="test")
    assert info.value.code == "invalid_transition"
    assert Voucher.all_objects.get(pk=hotspot.voucher.pk).status == "available"


def test_events_cannot_be_edited(hotspot):
    from django.db import DatabaseError, transaction

    event = VoucherEvent.objects.filter(voucher=hotspot.voucher).first()
    with pytest.raises(DatabaseError), transaction.atomic():
        VoucherEvent.objects.filter(pk=event.pk).update(reason="tampered")


def test_remaining_matches_package(hotspot):
    assert services.remaining(hotspot.voucher) == {"seconds_left": 3 * 3600, "bytes_left": None}


def test_normalize_and_format():
    assert services.normalize_code(" abcde-fghjk ") == "ABCDEFGHJK"
    assert services.format_code("ABCDEFGHJK") == "ABCDE FGHJK"
