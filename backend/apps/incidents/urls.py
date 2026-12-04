from django.urls import path

from . import views

urlpatterns = [
    path("admin/incidents", views.AdminIncidentsView.as_view(), name="admin-incidents"),
    path(
        "admin/incidents/<uuid:incident_id>",
        views.AdminIncidentDetailView.as_view(),
        name="admin-incident",
    ),
    path(
        "admin/incidents/<uuid:incident_id>/notify",
        views.AdminIncidentNotifyView.as_view(),
        name="admin-incident-notify",
    ),
    path(
        "businesses/<uuid:business_id>/incidents",
        views.BusinessIncidentsView.as_view(),
        name="business-incidents",
    ),
    path(
        "businesses/<uuid:business_id>/sms-usage",
        views.BusinessSmsUsageView.as_view(),
        name="business-sms-usage",
    ),
]
