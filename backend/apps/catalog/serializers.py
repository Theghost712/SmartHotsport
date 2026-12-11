from rest_framework import serializers

from .models import Package


class PackageSerializer(serializers.ModelSerializer):
    location_ids = serializers.SerializerMethodField()

    class Meta:
        model = Package
        fields = [
            "id",
            "name",
            "description",
            "price_tzs",
            "currency",
            "usage_seconds",
            "time_counting",
            "validity_seconds",
            "activation_deadline_days",
            "data_limit_bytes",
            "download_kbps",
            "upload_kbps",
            "device_limit",
            "status",
            "location_ids",
            "created_at",
            "updated_at",
        ]

    def get_location_ids(self, obj) -> list[str]:
        return [str(offer.location_id) for offer in obj.offers.all()]


class PackageWriteSerializer(serializers.Serializer):
    name = serializers.CharField(max_length=80)
    description = serializers.CharField(max_length=255, required=False, allow_blank=True)
    price_tzs = serializers.IntegerField(min_value=1, max_value=10_000_000)
    usage_seconds = serializers.IntegerField(min_value=60, allow_null=True, required=False)
    time_counting = serializers.ChoiceField(choices=["connected", "elapsed"])
    validity_seconds = serializers.IntegerField(min_value=60, max_value=366 * 24 * 3600)
    activation_deadline_days = serializers.IntegerField(min_value=1, max_value=3650, required=False)
    data_limit_bytes = serializers.IntegerField(
        min_value=1024 * 1024, allow_null=True, required=False
    )
    download_kbps = serializers.IntegerField(min_value=32, max_value=10_000_000)
    upload_kbps = serializers.IntegerField(min_value=32, max_value=10_000_000)
    device_limit = serializers.IntegerField(min_value=1, max_value=10, required=False)
    status = serializers.ChoiceField(choices=["active", "inactive"], required=False)
    location_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, max_length=500
    )
