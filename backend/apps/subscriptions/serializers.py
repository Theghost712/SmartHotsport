from rest_framework import serializers

from .models import Plan, Subscription


class PlanSerializer(serializers.ModelSerializer):
    class Meta:
        model = Plan
        fields = [
            "id",
            "name",
            "price_tzs_month",
            "max_locations",
            "max_devices",
            "sms_included_month",
            "is_active",
        ]


class SubscriptionSerializer(serializers.ModelSerializer):
    plan = PlanSerializer(read_only=True)
    state = serializers.SerializerMethodField()

    class Meta:
        model = Subscription
        fields = ["plan", "state", "period_end", "grace_end", "note", "updated_at"]

    def get_state(self, obj) -> str:
        return obj.state()


class SubscriptionWriteSerializer(serializers.Serializer):
    plan_id = serializers.UUIDField()
    period_end = serializers.DateTimeField()
    note = serializers.CharField(max_length=200, required=False, allow_blank=True, default="")
