from django.urls import include, path
from drf_spectacular.views import SpectacularAPIView, SpectacularSwaggerView

from apps.core.views import healthz
from apps.devices.views import setup_script_download
from apps.monitoring.views import metrics_view
from apps.payments.views import payment_webhook

urlpatterns = [
    path("healthz", healthz, name="healthz"),
    path("metrics", metrics_view, name="metrics"),
    path("api/v1/auth/", include("apps.accounts.urls")),
    path("api/v1/", include("apps.subscriptions.urls")),  # before tenancy's admin/<action>
    path("api/v1/", include("apps.tenancy.urls")),
    path("api/v1/", include("apps.locations.urls")),
    path("api/v1/", include("apps.catalog.urls")),
    path("api/v1/", include("apps.devices.urls")),
    path("api/v1/", include("apps.vouchers.urls")),
    path("api/v1/", include("apps.radius.urls")),
    path("api/v1/", include("apps.payments.urls")),
    path("api/v1/", include("apps.customers.urls")),
    path("api/v1/", include("apps.reporting.urls")),
    path("api/v1/", include("apps.incidents.urls")),
    path("api/v1/", include("apps.notifications.urls")),
    path("api/v1/", include("apps.support.urls")),
    path("api/v1/admin/", include("apps.audit.urls")),
    path("api/v1/admin/", include("apps.accounts.admin_urls")),
    path("d/setup/<str:token>.rsc", setup_script_download, name="device-setup-download"),
    path("webhooks/payments/<slug:provider>/", payment_webhook, name="payment-webhook"),
    path(
        "webhooks/payments/<slug:provider>/<str:hook>/",
        payment_webhook,
        name="payment-webhook-hook",
    ),
    path("", include("apps.portal.urls")),
    path("api/schema/", SpectacularAPIView.as_view(), name="schema"),
    path("api/docs/", SpectacularSwaggerView.as_view(url_name="schema"), name="api-docs"),
]
