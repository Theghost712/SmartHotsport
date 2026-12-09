"""Payment endpoints: dashboard, platform admin and provider webhooks (SDD 8.2, 8.4)."""

from django.http import HttpResponse, JsonResponse
from django.utils.dateparse import parse_date
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_POST
from drf_spectacular.utils import OpenApiParameter, extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.core.exceptions import ServiceError
from apps.core.pagination import paginate
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import reconciliation, refunds, services
from .models import Payment, ReconciliationRun
from .providers import ProviderError
from .serializers import (
    AdminPaymentSerializer,
    MerchantAccountSerializer,
    MerchantAccountWriteSerializer,
    PaymentDetailSerializer,
    PaymentSerializer,
    ReconciliationItemSerializer,
    ReconciliationRunSerializer,
    RefundCreateSerializer,
    RefundSerializer,
    ResolveSerializer,
)

READERS = frozenset({Role.OWNER, Role.MANAGER, Role.VIEWER})
OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})
OWNER = frozenset({Role.OWNER})


def _filter_payments(rows, params):
    if value := params.get("status"):
        rows = rows.filter(status=value)
    if value := params.get("reference"):
        rows = rows.filter(reference=value.strip().upper())
    for name in ("location_id", "package_id"):
        if value := params.get(name):
            rows = rows.filter(**{name: value})
    if params.get("needs_review") in ("1", "true"):
        rows = rows.filter(needs_review=True)
    if day := parse_date(params.get("from", "") or ""):
        rows = rows.filter(created_at__gte=reconciliation.day_bounds(day)[0])
    if day := parse_date(params.get("to", "") or ""):
        rows = rows.filter(created_at__lt=reconciliation.day_bounds(day)[1])
    return rows


class PaymentsView(BusinessScopedAPIView):
    allowed_roles = {"GET": READERS}

    @extend_schema(
        responses={200: PaymentSerializer(many=True)},
        parameters=[
            OpenApiParameter(name, str, required=False)
            for name in ("status", "reference", "location_id", "package_id", "from", "to")
        ],
    )
    def get(self, request, business_id):
        rows = Payment.objects.for_business(self.business).select_related(
            "voucher", "package", "location"
        )
        try:
            rows = _filter_payments(rows, request.query_params)
        except ValueError as exc:
            raise ServiceError("validation_error", "Invalid filter.") from exc
        return paginate(self, rows, PaymentSerializer)


class PaymentDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": READERS}

    @extend_schema(responses={200: PaymentDetailSerializer})
    def get(self, request, business_id, payment_id):
        return Response(
            PaymentDetailSerializer(services.get_payment(self.business, payment_id)).data
        )


class RefundsView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(
        request=RefundCreateSerializer,
        responses={201: RefundSerializer},
        parameters=[OpenApiParameter("Idempotency-Key", str, OpenApiParameter.HEADER)],
    )
    def post(self, request, business_id, payment_id):
        data = RefundCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        refund = refunds.request_refund(
            actor=request.user,
            business=self.business,
            payment_id=payment_id,
            idempotency_key=request.headers.get("Idempotency-Key", ""),
            request=request,
            **data.validated_data,
        )
        return Response(RefundSerializer(refund).data, status=status.HTTP_201_CREATED)


class MerchantAccountView(BusinessScopedAPIView):
    allowed_roles = {"GET": OWNER, "PUT": OWNER}
    writable_while_pending = True

    @extend_schema(responses={200: MerchantAccountSerializer})
    def get(self, request, business_id):
        merchant = services.get_merchant(self.business)
        if merchant is None:
            raise ServiceError("not_found", "No merchant account yet.", status_code=404)
        return Response(MerchantAccountSerializer(merchant).data)

    @extend_schema(
        request=MerchantAccountWriteSerializer, responses={200: MerchantAccountSerializer}
    )
    def put(self, request, business_id):
        data = MerchantAccountWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        merchant = services.save_merchant(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(MerchantAccountSerializer(merchant).data)


class MerchantAccountVerifyView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER}
    writable_while_pending = True

    @extend_schema(request=None, responses={200: MerchantAccountSerializer})
    def post(self, request, business_id):
        merchant = services.verify_merchant(
            actor=request.user, business=self.business, request=request
        )
        return Response(MerchantAccountSerializer(merchant).data)


# --- platform admin ------------------------------------------------------------


class AdminTransactionsView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: AdminPaymentSerializer(many=True)})
    def get(self, request):
        rows = Payment.all_objects.select_related("business", "voucher", "package", "location")
        if value := request.query_params.get("business_id"):
            rows = rows.filter(business_id=services_uuid(value))
        rows = _filter_payments(rows, request.query_params)
        return paginate(self, rows, AdminPaymentSerializer)


def services_uuid(value: str):
    import uuid

    try:
        return uuid.UUID(value)
    except ValueError as exc:
        raise ServiceError("validation_error", "business_id must be a UUID.") from exc


def _day(value: str):
    day = parse_date(value)
    if day is None:
        raise ServiceError("validation_error", "Use a date like 2027-03-14.")
    return day


class AdminReconciliationView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: ReconciliationRunSerializer(many=True)})
    def get(self, request, day):
        runs = (
            ReconciliationRun.all_objects.filter(day=_day(day))
            .select_related("business")
            .prefetch_related("items")
            .order_by("business__name")
        )
        return Response(ReconciliationRunSerializer(runs, many=True).data)

    @extend_schema(request=None, responses={200: ReconciliationRunSerializer(many=True)})
    def post(self, request, day):
        """Run, or re-run after an error, the reconciliation of one day."""
        runs = reconciliation.reconcile_day(_day(day))
        return Response(ReconciliationRunSerializer(runs, many=True).data)


class AdminReconciliationResolveView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=ResolveSerializer, responses={200: ReconciliationItemSerializer})
    def post(self, request, item_id):
        data = ResolveSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        item = reconciliation.resolve_item(
            actor=request.user, item_id=item_id, note=data.validated_data["note"], request=request
        )
        return Response(ReconciliationItemSerializer(item).data)


# --- provider webhooks (SDD 8.4) --------------------------------------------------


@csrf_exempt
@require_POST
def payment_webhook(request, provider, hook=""):
    params = request.GET.dict()
    if hook:
        params["hook"] = hook
    try:
        outcome = services.handle_callback(
            provider, headers=request.headers, body=request.body, params=params
        )
    except ProviderError:
        return HttpResponse(status=404)
    if outcome == "rejected":
        return JsonResponse({"error": {"code": "invalid_signature"}}, status=401)
    return JsonResponse({"status": outcome})
