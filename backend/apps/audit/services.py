import logging

from apps.core.logging import request_id_var

from .models import AuditLog

logger = logging.getLogger(__name__)


def _client_ip(request) -> str | None:
    # REMOTE_ADDR is the direct peer. Behind Nginx this becomes the real client
    # address once the proxy is configured to set it (SDD 12); never trust
    # X-Forwarded-For here, because a client can forge it.
    return request.META.get("REMOTE_ADDR") if request is not None else None


def record(
    action: str,
    *,
    actor=None,
    business=None,
    obj=None,
    request=None,
    details: dict | None = None,
) -> AuditLog:
    """Write one audit row. Call it inside the same transaction as the change it records."""
    if actor is not None and not getattr(actor, "is_authenticated", True):
        actor = None
    entry = AuditLog.objects.create(
        action=action,
        actor=actor,
        business=business,
        object_type=obj._meta.label_lower if obj is not None else "",
        object_id=str(obj.pk) if obj is not None else "",
        ip_address=_client_ip(request),
        user_agent=(request.META.get("HTTP_USER_AGENT", "")[:256] if request is not None else ""),
        request_id=request_id_var.get() or "",
        details=details or {},
    )
    logger.info(
        "audit",
        extra={
            "action": action,
            "business_id": str(business.pk) if business is not None else None,
            "object_id": entry.object_id,
        },
    )
    return entry
