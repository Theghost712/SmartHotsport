"""Ledger rules: balanced, append-only, idempotent, reversible (SDD 5.2, D-08)."""

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.ledger import services
from apps.ledger.models import LedgerEntry, LedgerTransaction

pytestmark = pytest.mark.django_db


def _sale(business, key="k1", amount=1500):
    return services.post(
        business_id=business.pk,
        kind="sale",
        idempotency_key=key,
        lines=[("cash_on_hand", amount), ("sales_revenue", -amount)],
    )


def test_unbalanced_lines_are_refused_in_python(make_business):
    with pytest.raises(services.LedgerError):
        services.post(
            business_id=make_business().pk,
            kind="sale",
            idempotency_key="x",
            lines=[("cash_on_hand", 100), ("sales_revenue", -90)],
        )


def test_database_refuses_an_unbalanced_transaction(make_business):
    business = make_business()
    with pytest.raises(DatabaseError), transaction.atomic():
        tx = LedgerTransaction.objects.create(
            business=business, kind="sale", idempotency_key="raw", occurred_at=timezone.now()
        )
        LedgerEntry.objects.create(
            business=business,
            transaction=tx,
            account=services.account(business.pk, "cash_on_hand"),
            amount_tzs=500,
        )
        with connection.cursor() as cursor:
            cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")


def test_balanced_transaction_passes_the_database_check(make_business):
    business = make_business()
    _sale(business)
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
    assert services.balances(business.pk) == {"cash_on_hand": 1500, "sales_revenue": -1500}


def test_same_key_posts_once(make_business):
    business = make_business()
    assert _sale(business).pk == _sale(business).pk
    assert LedgerTransaction.objects.count() == 1


def test_entries_cannot_be_edited_or_deleted(make_business):
    business = make_business()
    tx = _sale(business)
    with pytest.raises(DatabaseError), transaction.atomic():
        LedgerEntry.objects.filter(transaction=tx).update(amount_tzs=1)
    with pytest.raises(DatabaseError), transaction.atomic():
        LedgerTransaction.objects.filter(pk=tx.pk).delete()


def test_reversal_cancels_the_original(make_business, make_user):
    business = make_business()
    tx = _sale(business)
    reversal = services.reverse(original=tx, reason="Typed wrong amount", actor=make_user())
    assert reversal.reverses_id == tx.pk and reversal.kind == "reversal"
    assert services.balances(business.pk) == {"cash_on_hand": 0, "sales_revenue": 0}
    again = services.reverse(original=tx, reason="twice", actor=None)
    assert again.pk == reversal.pk


def test_printed_voucher_sale_is_posted_at_first_login(hotspot):
    from apps.vouchers.models import Voucher

    Voucher.all_objects.filter(pk=hotspot.voucher.pk).update(
        status="active", channel="printed", sold_at=timezone.now(), first_login_at=timezone.now()
    )
    assert services.post_printed_sales() == 1
    assert services.post_printed_sales() == 0
    assert services.balances(hotspot.business.pk) == {"cash_on_hand": 1000, "sales_revenue": -1000}
