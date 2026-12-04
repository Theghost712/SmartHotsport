from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.tenancy.access import ALL_ROLES, BusinessScopedAPIView, Role

from . import services
from .models import Location
from .serializers import LocationSerializer, LocationWriteSerializer

OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})


class LocationsView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "POST": OWNER_MANAGER}

    @extend_schema(responses={200: LocationSerializer(many=True)})
    def get(self, request, business_id):
        rows = Location.objects.for_business(self.business).order_by("name")
        if status_filter := request.query_params.get("status"):
            rows = rows.filter(status=status_filter)
        return Response(LocationSerializer(rows, many=True).data)

    @extend_schema(request=LocationWriteSerializer, responses={201: LocationSerializer})
    def post(self, request, business_id):
        data = LocationWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        location = services.create_location(
            actor=request.user, business=self.business, data=data.validated_data, request=request
        )
        return Response(LocationSerializer(location).data, status=status.HTTP_201_CREATED)


class LocationDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "PATCH": OWNER_MANAGER}

    @extend_schema(responses={200: LocationSerializer})
    def get(self, request, business_id, location_id):
        location = services.get_location(self.business, location_id)
        return Response(LocationSerializer(location).data)

    @extend_schema(request=LocationWriteSerializer, responses={200: LocationSerializer})
    def patch(self, request, business_id, location_id):
        location = services.get_location(self.business, location_id)
        data = LocationWriteSerializer(location, data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        location = services.update_location(
            actor=request.user, location=location, data=data.validated_data, request=request
        )
        return Response(LocationSerializer(location).data)
