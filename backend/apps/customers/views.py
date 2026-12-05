"""Customer endpoints (SDD 8.2: FR-095 to FR-100, FR-170)."""

from django.db.models import Count, Q, Sum
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.core.pagination import paginate
from apps.core.phone import normalize_phone
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import services
from .models import BlockedDevice, Customer
from .serializers import (
    BlockedDeviceSerializer,
    BlockSerializer,
    CustomerSerializer,
    DeviceBlockSerializer,
)

OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})
OWNER = frozenset({Role.OWNER})
PAID = ["successful", "refunded", "reversed"]


class CustomersView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER_MANAGER}

    @extend_schema(responses={200: CustomerSerializer(many=True)})
    def get(self, request, business_id):
        rows = Customer.objects.for_business(self.business).annotate(
            purchases=Count("payments", filter=Q(payments__status__in=PAID)),
            spent_tzs=Sum("payments__amount_tzs", filter=Q(payments__status="successful")),
        )
        if phone := request.query_params.get("phone"):
            rows = rows.filter(phone=normalize_phone(phone))
        if request.query_params.get("blocked") in ("1", "true"):
            rows = rows.filter(blocked_at__isnull=False)
        return paginate(self, rows, CustomerSerializer)


class CustomerBlockView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(request=BlockSerializer, responses={200: CustomerSerializer})
    def post(self, request, business_id, customer_id):
        data = BlockSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        customer = services.set_blocked(
            actor=request.user,
            customer=services.get_customer(self.business, customer_id),
            request=request,
            **data.validated_data,
        )
        return Response(CustomerSerializer(customer).data)


class CustomerExportView(BusinessScopedAPIView):
    """Everything held about one customer, as JSON (FR-170)."""

    allowed_roles = {"POST": OWNER}
    writable_while_pending = True

    @extend_schema(request=None, responses={200: dict})
    def post(self, request, business_id, customer_id):
        customer = services.get_customer(self.business, customer_id)
        data = services.personal_data(customer)
        # Purchases belong to the payments module; read through its public selector.
        from apps.payments.selectors import purchases_for_customer

        data["purchases"] = purchases_for_customer(customer)
        services.record_export(actor=request.user, customer=customer, request=request)
        response = Response(data)
        response["Content-Disposition"] = f'attachment; filename="customer-{customer.pk}.json"'
        return response


class CustomerPersonalDataView(BusinessScopedAPIView):
    allowed_roles = {"DELETE": OWNER}
    writable_while_pending = True

    @extend_schema(responses={204: None})
    def delete(self, request, business_id, customer_id):
        customer = services.get_customer(self.business, customer_id)
        services.delete_personal_data(actor=request.user, customer=customer, request=request)
        from apps.payments.selectors import forget_customer_numbers

        forget_customer_numbers(customer)
        return Response(status=status.HTTP_204_NO_CONTENT)


class CustomerDetailView(BusinessScopedAPIView):
    """One customer with purchase history and internet usage (FR-097, FR-098)."""

    allowed_roles = {"GET": OWNER_MANAGER}

    @extend_schema(responses={200: dict})
    def get(self, request, business_id, customer_id):
        from apps.payments.selectors import purchases_for_customer, usage_for_customer

        customer = services.get_customer(self.business, customer_id)
        purchases = purchases_for_customer(customer)
        return Response(
            {
                **CustomerSerializer(customer).data,
                "purchases": len([p for p in purchases if p["status"] in PAID]),
                "history": purchases[-50:],
                "usage": usage_for_customer(customer),
            }
        )


class BlockedDevicesView(BusinessScopedAPIView):
    """Phones blocked by MAC address (FR-099)."""

    allowed_roles = {"GET": OWNER_MANAGER, "POST": OWNER_MANAGER}

    @extend_schema(responses={200: BlockedDeviceSerializer(many=True)})
    def get(self, request, business_id):
        rows = BlockedDevice.objects.for_business(self.business)
        return Response(BlockedDeviceSerializer(rows, many=True).data)

    @extend_schema(request=DeviceBlockSerializer, responses={201: BlockedDeviceSerializer})
    def post(self, request, business_id):
        data = DeviceBlockSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        device = services.block_device(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(BlockedDeviceSerializer(device).data, status=status.HTTP_201_CREATED)


class BlockedDeviceDetailView(BusinessScopedAPIView):
    allowed_roles = {"DELETE": OWNER_MANAGER}

    @extend_schema(responses={204: None})
    def delete(self, request, business_id, device_id):
        services.unblock_device(
            actor=request.user, business=self.business, device_id=device_id, request=request
        )
        return Response(status=status.HTTP_204_NO_CONTENT)
