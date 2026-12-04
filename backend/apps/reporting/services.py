"""Reports calculated from the ledger, payments and accounting (SRS 3.12, SDD 9.2).

SQL here is built with f-strings only to insert column expressions chosen from fixed
dictionaries (SALES_KEYS, USAGE_KEYS, PERIODS); every value from a request is a bound
parameter. pyproject.toml therefore exempts this file from ruff's S608.

Sales come only from the ledger (FR-109 to FR-118): gross is what was credited to sales
revenue (a reversal lowers it), refunds and commissions are their own accounts, and net
is gross minus both. Days, weeks and months are East Africa Time.
"""

from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo

from django.conf import settings
from django.db import connection
from django.db.models import Count, F, Q, Sum
from django.db.models.functions import TruncDay, TruncMonth, TruncWeek
from django.utils import timezone
from django.utils.dateparse import parse_date

from apps.core.exceptions import ServiceError

MAX_DAYS = 366
PERIODS = ("day", "week", "month")
SALES_GROUPS = (*PERIODS, "location", "package", "method", "channel")
PAYMENT_GROUPS = (*PERIODS, "location", "status")
USAGE_GROUPS = (*PERIODS, "location", "device")


def tz() -> ZoneInfo:
    return ZoneInfo(settings.TIME_ZONE)


@dataclass
class Range:
    start_day: date
    end_day: date  # inclusive

    @property
    def start(self) -> datetime:
        return datetime.combine(self.start_day, time.min, tzinfo=tz())

    @property
    def end(self) -> datetime:
        return datetime.combine(self.end_day + timedelta(days=1), time.min, tzinfo=tz())


def parse_range(params) -> Range:
    today = timezone.localdate()
    try:
        end = parse_date(params.get("to") or "") or today
        start = parse_date(params.get("from") or "") or end - timedelta(days=29)
    except ValueError as exc:
        raise ServiceError("validation_error", "Use dates like 2027-03-14.") from exc
    if start > end:
        raise ServiceError("validation_error", "'from' must not be after 'to'.")
    if (end - start).days >= MAX_DAYS:
        raise ServiceError("validation_error", "A report can cover at most 366 days.")
    return Range(start, end)


def _group(params, allowed, default="day") -> str:
    group_by = params.get("group_by") or default
    if group_by not in allowed:
        raise ServiceError("validation_error", f"group_by must be one of: {', '.join(allowed)}.")
    return group_by


def _period_sql(column: str, period: str) -> str:
    return f"date_trunc('{period}', {column} AT TIME ZONE %(tz)s)::date"


# --- sales (ledger) ------------------------------------------------------------------


SALES_KEYS = {
    "location": ("tx.location_id::text", "COALESCE(l.name, 'Unknown location')"),
    "package": ("v.package_id::text", "COALESCE(p.name, 'Unknown package')"),
    "method": ("NULLIF(tx.payment_method, '')", "COALESCE(NULLIF(tx.payment_method, ''), 'other')"),
    "channel": ("NULLIF(tx.channel, '')", "COALESCE(NULLIF(tx.channel, ''), 'other')"),
}


def sales(business_id, rng: Range, group_by: str, *, location_id=None, cashier_id=None):
    if group_by in PERIODS:
        key = label = _period_sql("tx.occurred_at", group_by)
    else:
        key, label = SALES_KEYS[group_by]
    filters = ""
    params = {
        "business": str(business_id),
        "start": rng.start,
        "end": rng.end,
        "tz": settings.TIME_ZONE,
    }
    if location_id:
        filters += " AND tx.location_id = %(location)s"
        params["location"] = str(location_id)
    if cashier_id:
        # FR: a cashier sees only the sales of vouchers they made (SDD 10.2).
        filters += " AND v.created_by_id = %(cashier)s"
        params["cashier"] = str(cashier_id)
    sql = f"""
        WITH tx AS (
            SELECT t.id, t.kind, t.occurred_at, t.channel, t.payment_method, t.location_id,
                   t.voucher_id,
                   COALESCE(SUM(-e.amount_tzs) FILTER (WHERE a.code = 'sales_revenue'), 0)
                       AS revenue,
                   COALESCE(SUM(e.amount_tzs) FILTER (WHERE a.code = 'refunds'), 0) AS refunds,
                   COALESCE(SUM(e.amount_tzs) FILTER (WHERE a.code = 'agent_commission'), 0)
                       AS commissions
            FROM ledger_transactions t
            JOIN ledger_entries e ON e.transaction_id = t.id
            JOIN ledger_accounts a ON a.id = e.account_id
            WHERE t.business_id = %(business)s
              AND t.occurred_at >= %(start)s AND t.occurred_at < %(end)s
            GROUP BY t.id
        )
        SELECT {key} AS key, {label} AS label,
               COUNT(*) FILTER (WHERE tx.kind = 'sale') AS sales,
               COALESCE(SUM(tx.revenue), 0) AS gross_tzs,
               COALESCE(SUM(tx.refunds), 0) AS refunds_tzs,
               COALESCE(SUM(tx.commissions), 0) AS commissions_tzs,
               COALESCE(SUM(tx.revenue - tx.refunds - tx.commissions), 0) AS net_tzs
        FROM tx
        LEFT JOIN vouchers v ON v.id = tx.voucher_id
        LEFT JOIN packages p ON p.id = v.package_id
        LEFT JOIN locations l ON l.id = tx.location_id
        WHERE TRUE {filters}
        GROUP BY 1, 2
        ORDER BY 1 NULLS LAST
    """
    rows = _fetch(sql, params)  # key/label come only from SALES_KEYS or PERIODS
    return _with_totals(rows, ["sales", "gross_tzs", "refunds_tzs", "commissions_tzs", "net_tzs"])


def _fetch(sql: str, params) -> list[dict]:
    with connection.cursor() as cursor:
        cursor.execute(sql, params)
        names = [col.name for col in cursor.description]
        rows = []
        for record in cursor.fetchall():
            row = dict(zip(names, record, strict=True))
            for field in ("key", "label"):
                if isinstance(row.get(field), date):
                    row[field] = row[field].isoformat()
            rows.append(row)
        return rows


def _with_totals(rows: list[dict], fields: list[str]) -> dict:
    totals = {field: sum(int(row[field] or 0) for row in rows) for field in fields}
    for row in rows:
        for field in fields:
            row[field] = int(row[field] or 0)
    return {"rows": rows, "totals": totals}


# --- payments ---------------------------------------------------------------------------


def payments(business_id, rng: Range, group_by: str, *, location_id=None):
    from apps.payments.models import Payment

    rows = Payment.objects.for_business(business_id).filter(
        created_at__gte=rng.start, created_at__lt=rng.end
    )
    if location_id:
        rows = rows.filter(location_id=location_id)
    trunc = {"day": TruncDay, "week": TruncWeek, "month": TruncMonth}
    if group_by in PERIODS:
        rows = rows.annotate(key=trunc[group_by]("created_at", tzinfo=tz())).values("key")
    elif group_by == "location":
        rows = rows.values(key=F("location_id"))
    else:
        rows = rows.values(key=F("status"))
    paid = Q(status__in=["successful", "refunded"])
    rows = rows.annotate(
        attempts=Count("id"),
        successful=Count("id", filter=paid),
        failed=Count("id", filter=Q(status="failed")),
        expired=Count("id", filter=Q(status="expired")),
        refunded=Count("id", filter=Q(status="refunded")),
        amount_tzs=Sum("amount_tzs", filter=paid),
    ).order_by("key")
    names = {}
    if group_by == "location":
        from apps.locations.models import Location

        names = dict(Location.objects.for_business(business_id).values_list("id", "name"))
    out = []
    for row in rows:
        key = row["key"]
        if isinstance(key, datetime):
            key = timezone.localtime(key, tz()).date().isoformat()
        label = names.get(row["key"], str(key)) if group_by == "location" else str(key)
        attempts = row["attempts"]
        out.append(
            {
                "key": str(key),
                "label": label,
                "attempts": attempts,
                "successful": row["successful"],
                "failed": row["failed"],
                "expired": row["expired"],
                "refunded": row["refunded"],
                "amount_tzs": int(row["amount_tzs"] or 0),
                "success_rate": round(row["successful"] / attempts, 3) if attempts else 0.0,
            }
        )
    result = _with_totals(
        out, ["attempts", "successful", "failed", "expired", "refunded", "amount_tzs"]
    )
    attempts = result["totals"]["attempts"]
    result["totals"]["success_rate"] = (
        round(result["totals"]["successful"] / attempts, 3) if attempts else 0.0
    )
    return result


# --- usage (accounting) -----------------------------------------------------------------

USAGE_KEYS = {
    "location": ("d.location_id::text", "COALESCE(l.name, 'Unknown location')"),
    "device": ("r.device_id::text", "COALESCE(d.name, 'Unknown router')"),
}


def usage(business_id, rng: Range, group_by: str, *, location_id=None):
    if group_by in PERIODS:
        key = label = _period_sql("r.acctstarttime", group_by)
    else:
        key, label = USAGE_KEYS[group_by]
    params = {
        "business": str(business_id),
        "start": rng.start,
        "end": rng.end,
        "tz": settings.TIME_ZONE,
    }
    filters = ""
    if location_id:
        filters = " AND d.location_id = %(location)s"
        params["location"] = str(location_id)
    sql = f"""
        SELECT {key} AS key, {label} AS label,
               COUNT(*) AS sessions,
               COUNT(DISTINCT r.voucher_id) AS vouchers,
               COALESCE(SUM(r.acctsessiontime), 0) AS seconds,
               COALESCE(SUM(r.acctinputoctets), 0) AS upload_bytes,
               COALESCE(SUM(r.acctoutputoctets), 0) AS download_bytes
        FROM radacct r
        LEFT JOIN network_devices d ON d.id = r.device_id
        LEFT JOIN locations l ON l.id = d.location_id
        WHERE r.business_id = %(business)s
          AND r.acctstarttime >= %(start)s AND r.acctstarttime < %(end)s {filters}
        GROUP BY 1, 2
        ORDER BY 1 NULLS LAST
    """
    return _with_totals(
        _fetch(sql, params), ["sessions", "vouchers", "seconds", "upload_bytes", "download_bytes"]
    )


# --- overview (SDD 9.2) ---------------------------------------------------------------


def overview(business) -> dict:
    from apps.devices.models import NetworkDevice
    from apps.payments.models import MerchantAccount, Payment, ReconciliationItem
    from apps.radius.models import Radacct

    today = timezone.localdate()
    week = Range(today - timedelta(days=6), today)
    daily = {row["key"]: row for row in sales(business.pk, week, "day")["rows"]}
    series = []
    for offset in range(7):
        day = (week.start_day + timedelta(days=offset)).isoformat()
        row = daily.get(day, {})
        series.append({"day": day, "sales": row.get("sales", 0), "net_tzs": row.get("net_tzs", 0)})
    devices = dict(
        NetworkDevice.objects.for_business(business)
        .values("status")
        .annotate(n=Count("id"))
        .values_list("status", "n")
    )
    alerts = []
    for name in (
        NetworkDevice.objects.for_business(business)
        .filter(status="offline")
        .values_list("name", flat=True)[:10]
    ):
        alerts.append({"level": "warning", "code": "device_offline", "text": f"{name} is offline"})
    review = Payment.objects.for_business(business).filter(needs_review=True).count()
    if review:
        alerts.append(
            {
                "level": "warning",
                "code": "payments_review",
                "text": f"{review} payment(s) to review",
            }
        )
    if ReconciliationItem.objects.filter(business=business, status="open").exists():
        alerts.append(
            {"level": "info", "code": "reconciliation_open", "text": "Reconciliation flags open"}
        )
    merchant = MerchantAccount.objects.for_business(business).first()
    if merchant is None or merchant.status != "verified":
        alerts.append(
            {
                "level": "info",
                "code": "merchant_not_verified",
                "text": "Mobile money is off until the merchant account is verified",
            }
        )
    try:
        from apps.subscriptions.services import get_subscription

        subscription = get_subscription(business)
        if subscription and subscription.state() != "active":
            alerts.append(
                {
                    "level": "danger" if subscription.state() == "expired" else "warning",
                    "code": f"subscription_{subscription.state()}",
                    "text": "Subscription expired: online sales stopped"
                    if subscription.state() == "expired"
                    else "Subscription in grace period",
                }
            )
    except ImportError:
        pass
    return {
        "today": series[-1],
        "active_sessions": Radacct.objects.filter(
            business_id=business.pk, acctstoptime__isnull=True
        ).count(),
        "devices": {
            "online": devices.get("online", 0),
            "offline": devices.get("offline", 0),
            "pending": devices.get("pending", 0),
        },
        "sales_7_days": series,
        "alerts": alerts,
    }


def platform_summary(rng: Range) -> dict:
    """Platform totals for the Super Administrator (SDD 10.2)."""
    from apps.devices.models import NetworkDevice
    from apps.payments.models import Payment
    from apps.tenancy.models import Business

    paid = Payment.all_objects.filter(
        created_at__gte=rng.start, created_at__lt=rng.end, status__in=["successful", "refunded"]
    ).aggregate(count=Count("id"), amount=Sum("amount_tzs"))
    return {
        "from": rng.start_day.isoformat(),
        "to": rng.end_day.isoformat(),
        "businesses": dict(
            Business.objects.values("status").annotate(n=Count("id")).values_list("status", "n")
        ),
        "devices": dict(
            NetworkDevice.all_objects.values("status")
            .annotate(n=Count("id"))
            .values_list("status", "n")
        ),
        "online_payments": paid["count"],
        "online_payments_tzs": int(paid["amount"] or 0),
    }
