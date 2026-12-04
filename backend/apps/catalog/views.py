from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.tenancy.access import ALL_ROLES, BusinessScopedAPIView, Role

from . import services
from .models import Package
from .serializers import PackageSerializer, PackageWriteSerializer

OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})


class PackagesView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "POST": OWNER_MANAGER}

    @extend_schema(responses={200: PackageSerializer(many=True)})
    def get(self, request, business_id):
        rows = Package.objects.for_business(self.business).prefetch_related("offers")
        if status_filter := request.query_params.get("status"):
            rows = rows.filter(status=status_filter)
        else:
            rows = rows.exclude(status=Package.Status.ARCHIVED)
        return Response(PackageSerializer(rows, many=True).data)

    @extend_schema(request=PackageWriteSerializer, responses={201: PackageSerializer})
    def post(self, request, business_id):
        data = PackageWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        package = services.create_package(
            actor=request.user, business=self.business, data=data.validated_data, request=request
        )
        return Response(PackageSerializer(package).data, status=status.HTTP_201_CREATED)


class PackageDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "PATCH": OWNER_MANAGER}

    @extend_schema(responses={200: PackageSerializer})
    def get(self, request, business_id, package_id):
        return Response(PackageSerializer(services.get_package(self.business, package_id)).data)

    @extend_schema(request=PackageWriteSerializer, responses={200: PackageSerializer})
    def patch(self, request, business_id, package_id):
        package = services.get_package(self.business, package_id)
        data = PackageWriteSerializer(data=request.data, partial=True)
        data.is_valid(raise_exception=True)
        package = services.update_package(
            actor=request.user, package=package, data=data.validated_data, request=request
        )
        return Response(PackageSerializer(package).data)


class PackageArchiveView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(request=None, responses={200: PackageSerializer})
    def post(self, request, business_id, package_id):
        package = services.archive_package(
            actor=request.user,
            package=services.get_package(self.business, package_id),
            request=request,
        )
        return Response(PackageSerializer(package).data)
