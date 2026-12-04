import logging
import re
import time
import uuid

from .logging import request_id_var

logger = logging.getLogger("smarthotspot.request")

_VALID_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


class RequestIdMiddleware:
    """Gives every request an ID, logs one line per request, and echoes the ID back.

    A caller-supplied ``X-Request-ID`` is reused when it looks safe, so a request can
    be traced across Nginx and the app.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        incoming = request.headers.get("X-Request-ID", "")
        request_id = incoming if _VALID_REQUEST_ID.match(incoming) else uuid.uuid4().hex
        token = request_id_var.set(request_id)
        request.request_id = request_id
        started = time.monotonic()
        try:
            response = self.get_response(request)
            response["X-Request-ID"] = request_id
            logger.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "duration_ms": round((time.monotonic() - started) * 1000, 1),
                },
            )
            return response
        finally:
            request_id_var.reset(token)


class ApiSecurityHeadersMiddleware:
    """Strict headers on JSON endpoints (SDD 10.5). The portal sets its own CSP with a nonce,
    and the API docs page loads Swagger UI, so both are left alone."""

    PREFIXES = ("/api/v1/", "/webhooks/", "/metrics", "/healthz")
    CSP = "default-src 'none'; frame-ancestors 'none'; base-uri 'none'"

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if request.path.startswith(self.PREFIXES):
            response.setdefault("Content-Security-Policy", self.CSP)
            response.setdefault("Cache-Control", "no-store")
        response.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
        response.setdefault("Cross-Origin-Opener-Policy", "same-origin")
        return response
