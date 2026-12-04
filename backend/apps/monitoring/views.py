import hmac

from django.conf import settings
from django.http import HttpResponse
from django.views.decorators.http import require_GET

from . import metrics


@require_GET
def metrics_view(request):
    token = settings.METRICS_TOKEN
    given = request.headers.get("Authorization", "").removeprefix("Bearer ").strip()
    if not token or not hmac.compare_digest(given.encode(), token.encode()):
        return HttpResponse(status=404)  # do not advertise the endpoint
    return HttpResponse(metrics.render(), content_type="text/plain; version=0.0.4")
