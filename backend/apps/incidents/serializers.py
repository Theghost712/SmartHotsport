from rest_framework import serializers

from .models import SecurityIncident


class IncidentSerializer(serializers.ModelSerializer):
    business_ids = serializers.SerializerMethodField()

    class Meta:
        model = SecurityIncident
        fields = [
            "id",
            "title",
            "description",
            "severity",
            "status",
            "personal_data_involved",
            "detected_at",
            "contained_at",
            "closed_at",
            "commission_notified_at",
            "businesses_notified_at",
            "business_ids",
            "created_at",
        ]

    def get_business_ids(self, obj) -> list[str]:
        return [str(pk) for pk in obj.businesses.values_list("pk", flat=True)]


class IncidentWriteSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160)
    description = serializers.CharField()
    severity = serializers.ChoiceField(choices=SecurityIncident.Severity.choices)
    personal_data_involved = serializers.BooleanField(default=False)
    detected_at = serializers.DateTimeField()
    business_ids = serializers.ListField(
        child=serializers.UUIDField(), required=False, default=list
    )


class IncidentUpdateSerializer(serializers.Serializer):
    title = serializers.CharField(max_length=160, required=False)
    description = serializers.CharField(required=False)
    severity = serializers.ChoiceField(choices=SecurityIncident.Severity.choices, required=False)
    status = serializers.ChoiceField(choices=SecurityIncident.Status.choices, required=False)
    personal_data_involved = serializers.BooleanField(required=False)
    commission_notified = serializers.BooleanField(required=False)
    business_ids = serializers.ListField(child=serializers.UUIDField(), required=False)


class NotifySerializer(serializers.Serializer):
    message = serializers.CharField(max_length=400)


class BusinessIncidentSerializer(serializers.ModelSerializer):
    class Meta:
        model = SecurityIncident
        fields = ["id", "title", "severity", "status", "detected_at", "businesses_notified_at"]
