"""OpenAPI schema extensions, loaded when the core app starts."""

from drf_spectacular.authentication import SessionScheme


class SessionAuthentication401Scheme(SessionScheme):
    target_class = "apps.core.authentication.SessionAuthentication401"
