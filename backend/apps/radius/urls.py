from django.urls import path

from . import views

base = "businesses/<uuid:business_id>/sessions"

urlpatterns = [
    path(f"{base}/active", views.ActiveSessionsView.as_view(), name="sessions-active"),
    path(base, views.SessionHistoryView.as_view(), name="sessions"),
    path(
        f"{base}/<int:session_id>/disconnect",
        views.SessionDisconnectView.as_view(),
        name="session-disconnect",
    ),
]
