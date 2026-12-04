from rest_framework.authentication import SessionAuthentication


class SessionAuthentication401(SessionAuthentication):
    """Session authentication that answers 401 (not 403) when no one is logged in.

    DRF only returns 401 when the authenticator supplies a ``WWW-Authenticate``
    value; plain ``SessionAuthentication`` supplies none.
    """

    def authenticate_header(self, request):
        return "Session"
