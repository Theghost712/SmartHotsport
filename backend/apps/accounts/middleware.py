import time

from django.conf import settings
from django.contrib.auth import logout

_TOUCH_INTERVAL_SECONDS = 60


class IdleSessionTimeoutMiddleware:
    """Ends a session after 2 hours without a request (SDD 10.1).

    The last-activity time is rewritten at most once a minute, so ordinary requests
    do not each cause a session write.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, "user", None)
        if user is not None and user.is_authenticated:
            now = time.time()
            last = request.session.get("last_activity")
            if last is not None and now - last > settings.SESSION_IDLE_TIMEOUT_SECONDS:
                logout(request)
            elif last is None or now - last > _TOUCH_INTERVAL_SECONDS:
                request.session["last_activity"] = now
        return self.get_response(request)
