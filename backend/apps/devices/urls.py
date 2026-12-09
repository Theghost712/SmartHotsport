from django.urls import path

from . import views

base = "businesses/<uuid:business_id>/devices"

urlpatterns = [
    path(base, views.DevicesView.as_view(), name="devices"),
    path(f"{base}/<uuid:device_id>", views.DeviceDetailView.as_view(), name="device-detail"),
    path(
        f"{base}/<uuid:device_id>/setup-script",
        views.DeviceSetupScriptView.as_view(),
        name="device-setup-script",
    ),
    path(
        f"{base}/<uuid:device_id>/rotate-secrets",
        views.DeviceRotateSecretsView.as_view(),
        name="device-rotate-secrets",
    ),
    path(
        f"{base}/<uuid:device_id>/omada-controller",
        views.DeviceOmadaView.as_view(),
        name="device-omada-controller",
    ),
    path(
        f"{base}/<uuid:device_id>/health",
        views.DeviceHealthView.as_view(),
        name="device-health",
    ),
]
