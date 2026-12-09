from drf_spectacular.utils import extend_schema_field
from rest_framework import serializers

from apps.core.phone import mask_phone

from .models import MerchantAccount, Payment, ReconciliationItem, ReconciliationRun, Refund
from .providers import ProviderError, get_provider


class PaymentSerializer(serializers.ModelSerializer):
    msisdn = serializers.SerializerMethodField()
    package_name = serializers.CharField(source="package.name", read_only=True)
    location_name = serializers.CharField(source="location.name", read_only=True)
    voucher_code = serializers.CharField(source="voucher.code", read_only=True, default=None)

    class Meta:
        model = Payment
        fields = [
            "id",
            "reference",
            "provider",
            "provider_ref",
            "msisdn",
            "amount_tzs",
            "package_id",
            "package_name",
            "location_id",
            "location_name",
            "status",
            "failure_reason",
            "voucher_id",
            "voucher_code",
            "confirmed_at",
            "confirmed_by",
            "needs_review",
            "review_note",
            "created_at",
        ]

    def get_msisdn(self, obj) -> str:
        return mask_phone(obj.msisdn) if obj.msisdn.startswith("+") else obj.msisdn


class RefundSerializer(serializers.ModelSerializer):
    class Meta:
        model = Refund
        fields = [
            "id",
            "payment_id",
            "amount_tzs",
            "method",
            "status",
            "reason",
            "requested_by_id",
            "provider_ref",
            "last_error",
            "completed_at",
            "created_at",
        ]


class PaymentDetailSerializer(PaymentSerializer):
    refunds = RefundSerializer(many=True, read_only=True)
    events = serializers.SerializerMethodField()

    class Meta(PaymentSerializer.Meta):
        fields = [*PaymentSerializer.Meta.fields, "refunds", "events"]

    def get_events(self, obj) -> list[dict]:
        return [
            {"kind": e.kind, "outcome": e.outcome, "created_at": e.created_at}
            for e in obj.events.all()
        ]


class RefundCreateSerializer(serializers.Serializer):
    method = serializers.ChoiceField(choices=Refund.Method.choices)
    reason = serializers.CharField(max_length=200)


class MerchantAccountSerializer(serializers.ModelSerializer):
    callback_url = serializers.SerializerMethodField()

    class Meta:
        model = MerchantAccount
        fields = [
            "provider",
            "external_merchant_id",
            "status",
            "verified_at",
            "last_error",
            "updated_at",
            "callback_url",
        ]

    @extend_schema_field(serializers.CharField(allow_null=True))
    def get_callback_url(self, merchant) -> str | None:
        """The URL to register with the aggregator, for adapters that need one (AzamPay)."""
        try:
            build = getattr(get_provider(merchant.provider), "callback_url", None)
            return build(merchant) if build else None
        except ProviderError:
            return None


class MerchantAccountWriteSerializer(serializers.Serializer):
    provider = serializers.CharField(max_length=32)
    external_merchant_id = serializers.CharField(max_length=120)
    credentials = serializers.DictField(child=serializers.CharField(max_length=500))


class AdminPaymentSerializer(PaymentSerializer):
    business_id = serializers.UUIDField(read_only=True)
    business_name = serializers.CharField(source="business.name", read_only=True)

    class Meta(PaymentSerializer.Meta):
        fields = [*PaymentSerializer.Meta.fields, "business_id", "business_name"]


class ReconciliationItemSerializer(serializers.ModelSerializer):
    class Meta:
        model = ReconciliationItem
        fields = [
            "id",
            "reference",
            "case",
            "payment_id",
            "report_amount_tzs",
            "our_amount_tzs",
            "status",
            "resolution_note",
            "resolved_by_id",
            "resolved_at",
        ]


class ReconciliationRunSerializer(serializers.ModelSerializer):
    business_name = serializers.CharField(source="business.name", read_only=True)
    items = ReconciliationItemSerializer(many=True, read_only=True)

    class Meta:
        model = ReconciliationRun
        fields = [
            "id",
            "business_id",
            "business_name",
            "day",
            "provider",
            "status",
            "matched",
            "flagged",
            "report_total_tzs",
            "our_total_tzs",
            "error",
            "closed_at",
            "items",
        ]


class ResolveSerializer(serializers.Serializer):
    note = serializers.CharField(max_length=300)
