"""Report endpoints (SDD 8.2): /reports/{sales,payments,usage}[.csv|.pdf] and /overview."""

from django.http import HttpResponse
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.audit import services as audit
from apps.tenancy.access import ALL_ROLES, BusinessScopedAPIView, Role

from . import export, services

READERS = frozenset({Role.OWNER, Role.MANAGER, Role.VIEWER})
KINDS = {
    "sales": services.SALES_GROUPS,
    "payments": services.PAYMENT_GROUPS,
    "usage": services.USAGE_GROUPS,
}
PARAMS = [
    OpenApiParameter("from", str, description="First day, YYYY-MM-DD (default: 30 days ago)"),
    OpenApiParameter("to", str, description="Last day, YYYY-MM-DD (default: today)"),
    OpenApiParameter("group_by", str, description="day, week, month, location, ..."),
    OpenApiParameter("location_id", str),
]


class ReportView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES}

    @extend_schema(parameters=PARAMS, responses={200: dict})
    def get(self, request, business_id, report):
        kind, _, fmt = report.partition(".")
        if kind not in KINDS or fmt not in ("", "csv", "pdf"):
            raise NotFound("No such report.")
        role = self.membership.role
        if kind != "sales" and role not in READERS:
            raise PermissionDenied("Your role does not allow this report.")
        params = request.query_params
        rng = services.parse_range(params)
        group_by = services._group(params, KINDS[kind])
        location_id = params.get("location_id") or None
        if location_id:
            from apps.core.exceptions import ServiceError
            from apps.locations.models import Location

            try:
                found = Location.objects.for_business(self.business).filter(pk=location_id).exists()
            except Exception as exc:  # noqa: BLE001 - invalid UUID text
                raise ServiceError("validation_error", "location_id must be a UUID.") from exc
            if not found:
                raise NotFound("Location not found.")
        if kind == "sales":
            cashier = request.user.pk if role == Role.CASHIER else None
            data = services.sales(
                self.business.pk, rng, group_by, location_id=location_id, cashier_id=cashier
            )
        elif kind == "payments":
            data = services.payments(self.business.pk, rng, group_by, location_id=location_id)
        else:
            data = services.usage(self.business.pk, rng, group_by, location_id=location_id)
        meta = {
            "report": kind,
            "from": rng.start_day.isoformat(),
            "to": rng.end_day.isoformat(),
            "group_by": group_by,
            "location_id": location_id,
        }
        if not fmt:
            return Response({**meta, **data})
        audit.record(
            "report.exported",
            actor=request.user,
            business=self.business,
            request=request,
            details={**meta, "format": fmt},
        )
        name = f"{kind}-{meta['from']}-{meta['to']}.{fmt}"
        if fmt == "csv":
            response = HttpResponse(export.to_csv(kind, data), content_type="text/csv")
        else:
            title = f"{self.business.name}: {kind.capitalize()} report"
            subtitle = f"{meta['from']} to {meta['to']}, grouped by {group_by}"
            response = HttpResponse(
                export.to_pdf(kind, data, title=title, subtitle=subtitle),
                content_type="application/pdf",
            )
        response["Content-Disposition"] = f'attachment; filename="{name}"'
        return response


class OverviewView(BusinessScopedAPIView):
    allowed_roles = {"GET": READERS}

    @extend_schema(responses={200: dict})
    def get(self, request, business_id):
        return Response(services.overview(self.business))


class AdminSummaryView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(parameters=PARAMS[:2], responses={200: dict})
    def get(self, request):
        return Response(services.platform_summary(services.parse_range(request.query_params)))
