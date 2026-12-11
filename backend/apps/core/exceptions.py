"""One error shape for the whole API (SDD 8.1).

Every error response is ``{"error": {"code": ..., "message": ..., "details": {...}}}``
with a matching HTTP status, so clients can branch on a stable ``code``.
"""

import logging

from django.core.exceptions import PermissionDenied as DjangoPermissionDenied
from django.http import Http404
from rest_framework import exceptions as drf_exceptions
from rest_framework import status
from rest_framework.response import Response

logger = logging.getLogger(__name__)


class ServiceError(Exception):
    """A business-rule failure raised by service functions."""

    status_code = status.HTTP_400_BAD_REQUEST

    def __init__(
        self,
        code: str,
        message: str,
        *,
        status_code: int | None = None,
        details: dict | None = None,
    ) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.details = details or {}
        if status_code is not None:
            self.status_code = status_code


def _error_response(code: str, message: str, http_status: int, details=None, headers=None):
    body = {"error": {"code": code, "message": message, "details": details or {}}}
    return Response(body, status=http_status, headers=headers)


_DRF_CODES = {
    drf_exceptions.NotAuthenticated: "not_authenticated",
    drf_exceptions.AuthenticationFailed: "authentication_failed",
    drf_exceptions.PermissionDenied: "permission_denied",
    drf_exceptions.NotFound: "not_found",
    drf_exceptions.MethodNotAllowed: "method_not_allowed",
    drf_exceptions.NotAcceptable: "not_acceptable",
    drf_exceptions.UnsupportedMediaType: "unsupported_media_type",
    drf_exceptions.Throttled: "rate_limited",
    drf_exceptions.ParseError: "parse_error",
}


def api_exception_handler(exc, context):
    if isinstance(exc, ServiceError):
        return _error_response(exc.code, exc.message, exc.status_code, exc.details)

    if isinstance(exc, drf_exceptions.ValidationError):
        return _error_response(
            "validation_error",
            "Some fields are invalid.",
            status.HTTP_400_BAD_REQUEST,
            details=exc.detail
            if isinstance(exc.detail, dict)
            else {"non_field_errors": exc.detail},
        )

    if isinstance(exc, drf_exceptions.APIException):
        code = next(
            (value for cls, value in _DRF_CODES.items() if isinstance(exc, cls)),
            "error",
        )
        headers = {}
        auth_header = getattr(exc, "auth_header", None)
        if auth_header:
            headers["WWW-Authenticate"] = auth_header
        wait = getattr(exc, "wait", None)
        if wait:
            headers["Retry-After"] = str(int(wait))
        return _error_response(code, str(exc.detail), exc.status_code, headers=headers)

    # Django's own Http404 and PermissionDenied are not DRF exceptions, so map them here
    # as DRF would, instead of letting them fall through to the 500 below.
    if isinstance(exc, Http404):
        return _error_response("not_found", "Not found.", status.HTTP_404_NOT_FOUND)
    if isinstance(exc, DjangoPermissionDenied):
        return _error_response(
            "permission_denied",
            "You do not have permission to do this.",
            status.HTTP_403_FORBIDDEN,
        )

    # Anything else is a bug. Log the traceback and still answer in the one error shape
    # (README: every error response has the same shape), without leaking the details.
    logger.exception("unhandled_api_exception")
    return _error_response(
        "internal_error",
        "Something went wrong on our side. Try again; if it keeps happening, contact support.",
        status.HTTP_500_INTERNAL_SERVER_ERROR,
    )


def uuid_param(value: str, name: str):
    """A query-string UUID, or a 400 ``validation_error`` naming the parameter.

    Filtering a UUID column with a non-UUID string raises Django's own ValidationError,
    which the API handler does not map, so it would surface as a 500.
    """
    import uuid

    try:
        return uuid.UUID(str(value))
    except ValueError as exc:
        raise ServiceError(
            "validation_error",
            f"{name} must be a UUID.",
            details={name: ["Must be a UUID."]},
        ) from exc
