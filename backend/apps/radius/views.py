from datetime import datetime

from django.utils.dateparse import parse_date, parse_datetime
from drf_spectacular.utils import extend_schema
from rest_framework.pagination import CursorPagination
from rest_framework.response import Response

from apps.core.exceptions import ServiceError, uuid_param
from apps.devices.models import NetworkDevice
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import sessions
from .models import Radacct
from .serializers import SessionSerializer

VIEWERS = frozenset({Role.OWNER, Role.MANAGER, Role.VIEWER})
OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})


class NewestSessionsFirst(CursorPagination):
    ordering = ("-acctstarttime", "-radacctid")
    page_size = 50
    page_size_query_param = "limit"
    max_page_size = 100


def _devices(business):
    return {
        device.id: device
        for device in NetworkDevice.objects.for_business(business).select_related("location")
    }


def _when(value: str | None):
    if not value:
        return None
    parsed = parse_datetime(value)
    if parsed is None:
        day = parse_date(value)
        if day is None:
            raise ServiceError("invalid_date", f"Not a date: {value}", status_code=400)
        parsed = datetime(day.year, day.month, day.day)
    return parsed


class ActiveSessionsView(BusinessScopedAPIView):
    allowed_roles = {"GET": VIEWERS}

    @extend_schema(responses={200: SessionSerializer(many=True)})
    def get(self, request, business_id):
        rows = sessions.open_sessions(self.business.pk).order_by("-acctstarttime")[:1000]
        context = {"devices": _devices(self.business)}
        return Response(SessionSerializer(rows, many=True, context=context).data)


class SessionHistoryView(BusinessScopedAPIView):
    allowed_roles = {"GET": VIEWERS}

    @extend_schema(responses={200: SessionSerializer(many=True)})
    def get(self, request, business_id):
        rows = Radacct.objects.filter(business_id=self.business.pk)
        params = request.query_params
        if start := _when(params.get("from")):
            rows = rows.filter(acctstarttime__gte=start)
        if end := _when(params.get("to")):
            rows = rows.filter(acctstarttime__lt=end)
        for field in ("voucher_id", "device_id"):
            if value := params.get(field):
                rows = rows.filter(**{field: uuid_param(value, field)})
        if location_id := params.get("location_id"):
            rows = rows.filter(
                device_id__in=NetworkDevice.objects.for_business(self.business)
                .filter(location_id=uuid_param(location_id, "location_id"))
                .values("id")
            )
        paginator = NewestSessionsFirst()
        page = paginator.paginate_queryset(rows, request, view=self)
        data = SessionSerializer(page, many=True, context={"devices": _devices(self.business)})
        return paginator.get_paginated_response(data.data)


class SessionDisconnectView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(request=None, responses={200: SessionSerializer})
    def post(self, request, business_id, session_id):
        session = sessions.end_session(
            actor=request.user, business=self.business, session_id=session_id, request=request
        )
        return Response(
            SessionSerializer(session, context={"devices": _devices(self.business)}).data
        )
