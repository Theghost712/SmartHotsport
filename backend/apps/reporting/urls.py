from django.urls import path

from . import views

base = "businesses/<uuid:business_id>"

urlpatterns = [
    path(f"{base}/overview", views.OverviewView.as_view(), name="overview"),
    path(f"{base}/reports/<str:report>", views.ReportView.as_view(), name="report"),
    path("admin/reports/summary", views.AdminSummaryView.as_view(), name="admin-summary"),
]
