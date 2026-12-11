"""Retention periods applied automatically (SRS 4.7, NFR-050)."""

from datetime import timedelta

import pytest
from django.db import DatabaseError, connection, transaction
from django.utils import timezone

from apps.audit import services as audit
from apps.audit.models import AuditLog
from apps.customers.models import Customer
from apps.devices.models import DeviceHealth
from apps.retention import services
from apps.retention.models import SessionMonthlyTotal

pytestmark = pytest.mark.django_db


def test_old_device_logs_go_recent_stay(hotspot):
    old = timezone.now() - timedelta(days=200)
    for when in (old, timezone.now()):
        DeviceHealth.objects.create(
            business=hotspot.business, device=hotspot.device, checked_at=when, ok=True
        )
    result = services.cleanup()
    assert result["device_health"] == 1
    assert DeviceHealth.objects.count() == 1


def test_audit_rows_older_than_24_months_are_removed_only_by_retention(make_user):
    entry = audit.record("test.old", actor=make_user())
    with connection.cursor() as cursor:
        cursor.execute("SET CONSTRAINTS ALL IMMEDIATE")
        cursor.execute("ALTER TABLE audit_logs DISABLE TRIGGER audit_logs_append_only")
        cursor.execute(
            "UPDATE audit_logs SET created_at = now() - interval '800 days' WHERE id = %s",
            [entry.pk],
        )
        cursor.execute("ALTER TABLE audit_logs ENABLE TRIGGER audit_logs_append_only")
    audit.record("test.new")
    with pytest.raises(DatabaseError), transaction.atomic():
        AuditLog.objects.filter(pk=entry.pk).delete()  # ordinary code still cannot
    assert services.purge_audit_logs(timezone.now() - timedelta(days=730)) == 1
    assert list(AuditLog.objects.values_list("action", flat=True)) == ["test.new"]


def test_recent_audit_rows_cannot_be_purged_even_by_retention():
    audit.record("test.recent")
    with pytest.raises(DatabaseError), transaction.atomic():
        services.purge_audit_logs(timezone.now() + timedelta(days=1))


def test_inactive_customers_are_anonymised(hotspot):
    stale = Customer.objects.create(business=hotspot.business, phone="+255754000001")
    Customer.all_objects.filter(pk=stale.pk).update(
        created_at=timezone.now() - timedelta(days=800),
        last_purchase_at=timezone.now() - timedelta(days=760),
    )
    fresh = Customer.objects.create(
        business=hotspot.business, phone="+255754000002", last_purchase_at=timezone.now()
    )
    assert services.anonymise_inactive_customers(timezone.now()) == 1
    stale.refresh_from_db()
    fresh.refresh_from_db()
    assert stale.phone is None and fresh.phone == "+255754000002"


def test_old_session_partitions_become_monthly_totals(hotspot):
    with connection.cursor() as cursor:
        cursor.execute(
            "CREATE TABLE radacct_2020_01 PARTITION OF radacct "
            "FOR VALUES FROM ('2020-01-01') TO ('2020-02-01')"
        )
        cursor.execute(
            """
            INSERT INTO radacct (acctsessionid, acctuniqueid, username, nasipaddress,
                                 acctstarttime, acctsessiontime, acctinputoctets,
                                 acctoutputoctets)
            VALUES ('o1', 'o1', %s, %s, '2020-01-15', 120, 10, 20),
                   ('o2', 'o2', %s, %s, '2020-01-16', 60, 1, 2)
            """,
            [hotspot.voucher.code, hotspot.device.tunnel_ip] * 2,
        )
    assert services.retire_session_partitions() == ["radacct_2020_01"]
    total = SessionMonthlyTotal.objects.get()
    assert (total.sessions, total.session_seconds, total.output_octets) == (2, 180, 22)
    assert total.business_id == hotspot.business.pk
    with connection.cursor() as cursor:
        cursor.execute("SELECT to_regclass('radacct_2020_01')")
        assert cursor.fetchone()[0] is None
    assert services.retire_session_partitions() == []
