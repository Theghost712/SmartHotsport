from django.http import HttpResponse
from drf_spectacular.utils import OpenApiResponse, extend_schema
from rest_framework import status
from rest_framework.response import Response

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.core.pagination import paginate
from apps.tenancy.access import ALL_ROLES, BusinessScopedAPIView, Role

from . import pdf, services
from .models import Voucher, VoucherBatch
from .serializers import (
    BatchCreateSerializer,
    BatchSerializer,
    SuspendSerializer,
    VoucherCreateSerializer,
    VoucherDetailSerializer,
    VoucherSerializer,
)

OWNER_MANAGER = frozenset({Role.OWNER, Role.MANAGER})
SELLERS = frozenset({Role.OWNER, Role.MANAGER, Role.CASHIER})


class VouchersView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES, "POST": SELLERS}

    @extend_schema(responses={200: VoucherSerializer(many=True)})
    def get(self, request, business_id):
        rows = Voucher.objects.for_business(self.business)
        params = request.query_params
        if code := params.get("code"):
            rows = rows.filter(code=services.normalize_code(code))
        for field in ("status", "channel", "batch_id", "package_id"):
            if value := params.get(field):
                rows = rows.filter(**{field: value})
        return paginate(self, rows, VoucherSerializer)

    @extend_schema(request=VoucherCreateSerializer, responses={201: VoucherSerializer})
    def post(self, request, business_id):
        data = VoucherCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        voucher = services.create_single(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(VoucherSerializer(voucher).data, status=status.HTTP_201_CREATED)


class VoucherDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": ALL_ROLES}

    @extend_schema(responses={200: VoucherDetailSerializer})
    def get(self, request, business_id, voucher_id):
        voucher = services.get_voucher(self.business, voucher_id)
        left = services.remaining(voucher)
        voucher.seconds_left = left["seconds_left"]
        voucher.bytes_left = left["bytes_left"]
        return Response(VoucherDetailSerializer(voucher).data)


class VoucherSuspendView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(request=SuspendSerializer, responses={200: VoucherSerializer})
    def post(self, request, business_id, voucher_id):
        data = SuspendSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        voucher = services.suspend(
            actor=request.user,
            voucher=services.get_voucher(self.business, voucher_id),
            reason=data.validated_data["reason"],
            request=request,
        )
        return Response(VoucherSerializer(voucher).data)


class VoucherRestoreView(BusinessScopedAPIView):
    allowed_roles = {"POST": OWNER_MANAGER}

    @extend_schema(request=None, responses={200: VoucherSerializer})
    def post(self, request, business_id, voucher_id):
        voucher = services.restore(
            actor=request.user,
            voucher=services.get_voucher(self.business, voucher_id),
            request=request,
        )
        return Response(VoucherSerializer(voucher).data)


class BatchesView(BusinessScopedAPIView):
    allowed_roles = {"GET": SELLERS, "POST": SELLERS}

    @extend_schema(responses={200: BatchSerializer(many=True)})
    def get(self, request, business_id):
        rows = VoucherBatch.objects.for_business(self.business).select_related("package")
        return paginate(self, rows, BatchSerializer)

    @extend_schema(request=BatchCreateSerializer, responses={201: BatchSerializer})
    def post(self, request, business_id):
        data = BatchCreateSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        batch = services.create_batch(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(BatchSerializer(batch).data, status=status.HTTP_201_CREATED)


def _get_batch(business, batch_id) -> VoucherBatch:
    batch = VoucherBatch.objects.for_business(business).filter(pk=batch_id).first()
    if batch is None:
        raise ServiceError("not_found", "Batch not found.", status_code=404)
    return batch


class BatchDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": SELLERS}

    @extend_schema(responses={200: BatchSerializer})
    def get(self, request, business_id, batch_id):
        return Response(BatchSerializer(_get_batch(self.business, batch_id)).data)


class BatchPdfView(BusinessScopedAPIView):
    allowed_roles = {"GET": SELLERS}

    @extend_schema(responses={(200, "application/pdf"): OpenApiResponse(description="PDF")})
    def get(self, request, business_id, batch_id):
        batch = _get_batch(self.business, batch_id)
        vouchers = (
            Voucher.objects.for_business(self.business)
            .filter(batch=batch, status=Voucher.Status.AVAILABLE)
            .order_by("created_at", "code")
        )
        content = pdf.render_batch(
            list(vouchers),
            business_name=self.business.name,
            accent_hex=self.business.portal_color,
        )
        audit.record(
            "voucher_batch.printed",
            actor=request.user,
            business=self.business,
            obj=batch,
            request=request,
        )
        response = HttpResponse(content, content_type="application/pdf")
        response["Content-Disposition"] = f'attachment; filename="vouchers-{batch.id}.pdf"'
        response["Cache-Control"] = "no-store"
        return response
