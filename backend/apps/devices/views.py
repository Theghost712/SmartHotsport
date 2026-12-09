from django.http import Http404, HttpResponse
from django.views.decorators.http import require_GET
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.core import ratelimit
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import services
from .models import DeviceHealth, NetworkDevice
from .serializers import (
    DeviceCreateSerializer,
    DeviceHealthSerializer,
    DeviceSerializer,
    OmadaSettingsSerializer,
    SetupScriptSerializer,
)

OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})


class DevicesView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER_MANAGER, "POST": OWNER_MANAGER}

    @extend_schema(responses={200: DeviceSerializer(many=True)})
    def get(self, request, business_id):
        rows = NetworkDevice.objects.for_business(self.business).select_related("location")
        if request.query_params.get("include_removed") != "true":
            rows = rows.exclude(status=NetworkDevice.Status.REMOVED)
        if location_id := request.query_params.get("location_id"):
            rows = rows.filter(location_id=location_id)
        return Response(DeviceSerializer(rows, many=True).data)

    @extend_schema(request=DeviceCreateSerializer, responses={201: DeviceSerializer})
    def post(self, request, business_id):
        data = DeviceCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        device = services.register_device(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(DeviceSerializer(device).data, status=status.HTTP_201_CREATED)


class DeviceDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER_MANAGER, "DELETE": OWNER_MANAGER}

    @extend_schema(responses={200: DeviceSerializer})
    def get(self, request, business_id, device_id):
        return Response(DeviceSerializer(services.get_device(self.business, device_id)).data)

    @extend_schema(responses={204: None})
    def delete(self, request, business_id, device_id):
        services.remove_device(
            actor=request.user,
            device=services.get_device(self.business, device_id),
            request=request,
        )
        return Response(status=status.HTTP_204_NO_CONTENT)


class DeviceSetupScriptView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}
    rotation = False

    @extend_schema(request=None, responses={200: SetupScriptSerializer})
    def post(self, request, business_id, device_id):
        result = services.issue_setup_script(
            actor=request.user,
            device=services.get_device(self.business, device_id),
            request=request,
            rotation=self.rotation,
        )
        response = Response(SetupScriptSerializer(result).data)
        response["Cache-Control"] = "no-store"
        return response


class DeviceRotateSecretsView(DeviceSetupScriptView):
    rotation = True


class DeviceOmadaView(BusinessScopedAPIView):
    """Save an Omada controller's details, then check them by logging in."""

    allowed_roles = {"PUT": OWNER_MANAGER}

    @extend_schema(request=OmadaSettingsSerializer, responses={200: DeviceSerializer})
    def put(self, request, business_id, device_id):
        data = OmadaSettingsSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        device = services.configure_omada(
            actor=request.user,
            device=services.get_device(self.business, device_id),
            settings_in=data.validated_data,
            request=request,
        )
        services.check_device(device)
        device.refresh_from_db()
        response = Response(DeviceSerializer(device).data)
        response["Cache-Control"] = "no-store"
        return response


class DeviceHealthView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER_MANAGER}

    @extend_schema(responses={200: DeviceHealthSerializer(many=True)})
    def get(self, request, business_id, device_id):
        device = services.get_device(self.business, device_id)
        rows = DeviceHealth.objects.filter(device=device).order_by("-checked_at")[:200]
        return Response(DeviceHealthSerializer(rows, many=True).data)


@require_GET
def setup_script_download(request, token: str):
    """One-time script download for ``/tool fetch`` on the router (no account needed)."""
    ip = request.META.get("REMOTE_ADDR", "")
    if ratelimit.increment("setup-download", ip, 3600) > 30:
        return HttpResponse("Too many requests\n", status=429, content_type="text/plain")
    script = services.take_setup_script(token)
    if script is None:
        raise Http404
    response = HttpResponse(script, content_type="text/plain; charset=utf-8")
    response["Cache-Control"] = "no-store"
    return response
