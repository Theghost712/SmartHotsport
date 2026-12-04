"""Sessions from RADIUS accounting: usage roll-up, limits, stale sessions, disconnects.

SDD 6.3: the usage job runs every minute, totals time and bytes per active voucher,
marks vouchers Used or Expired, and ends any session past its limits; sessions with
no update for 15 minutes are closed as stale (FR-163).
"""

import logging
from datetime import timedelta

from django.conf import settings
from django.db import connection, transaction
from django.utils import timezone

from apps.core.exceptions import ServiceError
from apps.devices.drivers import DriverError, get_driver
from apps.devices.models import NetworkDevice

from . import coa
from .models import Radacct

logger = logging.getLogger(__name__)

ROLLUP_SQL = """
UPDATE vouchers v
SET used_seconds = s.secs, used_bytes = s.octets, updated_at = now()
FROM (
    SELECT r.voucher_id,
           SUM(COALESCE(r.acctsessiontime, 0)
               + CASE WHEN r.acctstoptime IS NULL
                      THEN GREATEST(0, floor(extract(epoch FROM
                               now() - COALESCE(r.acctupdatetime, r.acctstarttime))))::bigint
                      ELSE 0 END) AS secs,
           SUM(COALESCE(r.acctinputoctets, 0) + COALESCE(r.acctoutputoctets, 0)) AS octets
    FROM radacct r
    JOIN vouchers a ON a.id = r.voucher_id AND a.status = 'active'
    WHERE r.acctstarttime >= a.first_login_at - interval '1 minute'
    GROUP BY r.voucher_id
) s
WHERE v.id = s.voucher_id
  AND (v.used_seconds, v.used_bytes) IS DISTINCT FROM (s.secs, s.octets)
"""

# Active vouchers whose time or data has run out, and which status they move to.
FINISHED_SQL = """
SELECT v.id,
       CASE WHEN v.expires_at IS NOT NULL AND v.expires_at <= now() THEN 'expired'
            ELSE 'used' END
FROM vouchers v
WHERE v.status = 'active'
  AND (voucher_seconds_left(v) <= 0
       OR COALESCE(voucher_bytes_left(v), 1) <= 0)
"""


def usage_rollup() -> dict:
    from apps.vouchers.models import Voucher
    from apps.vouchers.services import change_status

    with transaction.atomic(), connection.cursor() as cursor:
        cursor.execute(ROLLUP_SQL)
        updated = cursor.rowcount
        cursor.execute(FINISHED_SQL)
        finished = cursor.fetchall()
    ended = 0
    for voucher_id, to_status in finished:
        with transaction.atomic():
            voucher = (
                Voucher.all_objects.select_for_update()
                .filter(pk=voucher_id, status=Voucher.Status.ACTIVE)
                .first()
            )
            if voucher is None:
                continue
            change_status(voucher, to_status, reason=f"limit_reached:{to_status}")
        ended += disconnect_voucher_sessions(voucher_id, cause="Session-Timeout")
    return {"updated": updated, "finished": len(finished), "sessions_ended": ended}


def close_stale_sessions() -> int:
    """Close sessions with no accounting for 3 intervals (FR-163)."""
    cutoff = timezone.now() - timedelta(seconds=settings.RADIUS_STALE_AFTER_SECONDS)
    with connection.cursor() as cursor:
        cursor.execute(
            """
            UPDATE radacct
            SET acctstoptime = COALESCE(acctupdatetime, acctstarttime),
                acctterminatecause = 'Stale-Session'
            WHERE acctstoptime IS NULL
              AND COALESCE(acctupdatetime, acctstarttime) < %s
            """,
            [cutoff],
        )
        return cursor.rowcount


def open_sessions(business_id):
    return Radacct.objects.filter(business_id=business_id, acctstoptime__isnull=True)


def disconnect_session(session: Radacct, *, cause: str = "Admin-Reset") -> bool:
    """End one session: RADIUS Disconnect first, then the router API (FR-136)."""
    from apps.devices.services import radius_secret

    device = NetworkDevice.all_objects.filter(pk=session.device_id).first()
    if device is None or device.status == NetworkDevice.Status.REMOVED:
        return False
    secret = radius_secret(device)
    if secret and settings.DEVICE_DRIVER_MODE != "fake":
        try:
            if coa.send_disconnect(
                host=str(session.nasipaddress),
                port=settings.RADIUS_COA_PORT,
                secret=secret,
                username=session.username or "",
                session_id=session.acctsessionid,
                framed_ip=session.framedipaddress,
            ):
                logger.info("session_disconnected", extra={"via": "coa", "cause": cause})
                return True
        except (OSError, coa.CoaError) as exc:
            logger.warning("coa_failed", extra={"error": str(exc)})
    try:
        removed = get_driver(device).disconnect(device, username=session.username or "")
    except DriverError as exc:
        logger.warning("api_disconnect_failed", extra={"error": str(exc)})
        return False
    logger.info("session_disconnected", extra={"via": "api", "cause": cause})
    return removed > 0


def disconnect_voucher_sessions(voucher_id, *, cause: str) -> int:
    ended = 0
    for session in Radacct.objects.filter(voucher_id=voucher_id, acctstoptime__isnull=True):
        if disconnect_session(session, cause=cause):
            ended += 1
    return ended


def end_session(*, actor, business, session_id, request=None) -> Radacct:
    """An owner or manager ends a session from the dashboard (FR-107)."""
    from apps.audit import services as audit

    session = Radacct.objects.filter(
        business_id=business.pk, radacctid=session_id, acctstoptime__isnull=True
    ).first()
    if session is None:
        raise ServiceError("not_found", "Active session not found.", status_code=404)
    if not disconnect_session(session, cause="Admin-Reset"):
        raise ServiceError(
            "router_unreachable",
            "The router could not be reached. Try again in a minute.",
            status_code=502,
        )
    audit.record(
        "session.ended",
        actor=actor,
        business=business,
        request=request,
        details={"session_id": session_id, "username": session.username},
    )
    return session


def ensure_partitions(months_ahead: int = 2) -> list[str]:
    with connection.cursor() as cursor:
        cursor.execute("SELECT radacct_ensure_partitions(%s)", [months_ahead])
        return [row[0] for row in cursor.fetchall()]
