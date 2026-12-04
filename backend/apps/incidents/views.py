from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.core.pagination import paginate
from apps.notifications.services import sms_usage
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import services
from .models import SecurityIncident
from .serializers import (
    BusinessIncidentSerializer,
    IncidentSerializer,
    IncidentUpdateSerializer,
    IncidentWriteSerializer,
    NotifySerializer,
)

OWNER = frozenset({Role.OWNER})


class AdminIncidentsView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: IncidentSerializer(many=True)})
    def get(self, request):
        rows = SecurityIncident.objects.prefetch_related("businesses")
        if value := request.query_params.get("status"):
            rows = rows.filter(status=value)
        return paginate(self, rows, IncidentSerializer, ordering="-detected_at")

    @extend_schema(request=IncidentWriteSerializer, responses={201: IncidentSerializer})
    def post(self, request):
        data = IncidentWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        values = dict(data.validated_data)
        incident = services.record(
            actor=request.user,
            data=values,
            business_ids=values.pop("business_ids"),
            request=request,
        )
        return Response(IncidentSerializer(incident).data, status=status.HTTP_201_CREATED)


class AdminIncidentDetailView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=IncidentUpdateSerializer, responses={200: IncidentSerializer})
    def patch(self, request, incident_id):
        data = IncidentUpdateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        incident = services.update(
            actor=request.user,
            incident=services.get_incident(incident_id),
            data=data.validated_data,
            request=request,
        )
        return Response(IncidentSerializer(incident).data)


class AdminIncidentNotifyView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=NotifySerializer, responses={200: dict})
    def post(self, request, incident_id):
        data = NotifySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        owners = services.notify_businesses(
            actor=request.user,
            incident=services.get_incident(incident_id),
            message=data.validated_data["message"],
            request=request,
        )
        return Response({"owners_notified": owners})


class BusinessIncidentsView(BusinessScopedAPIView):
    """Incidents this business was told about (FR-172)."""

    allowed_roles = {"GET": OWNER}

    @extend_schema(responses={200: BusinessIncidentSerializer(many=True)})
    def get(self, request, business_id):
        rows = SecurityIncident.objects.filter(
            businesses=self.business, businesses_notified_at__isnull=False
        )
        return Response(BusinessIncidentSerializer(rows, many=True).data)


class BusinessSmsUsageView(BusinessScopedAPIView):
    """SMS sent for this business, by month (FR-167)."""

    allowed_roles = {"GET": OWNER}

    @extend_schema(responses={200: dict})
    def get(self, request, business_id):
        return Response({"months": sms_usage(self.business.pk)})
