"""Subscription endpoints: the business sees its own; the platform admin sets them."""

from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsSuperAdmin
from apps.audit import services as audit
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import services
from .models import Plan
from .serializers import PlanSerializer, SubscriptionSerializer, SubscriptionWriteSerializer


class BusinessSubscriptionView(BusinessScopedAPIView):
    allowed_roles = {"GET": frozenset({Role.OWNER})}

    @extend_schema(responses={200: SubscriptionSerializer})
    def get(self, request, business_id):
        subscription = services.get_subscription(self.business)
        if subscription is None:
            return Response({"plan": None, "state": "none"})
        return Response(SubscriptionSerializer(subscription).data)


class AdminPlansView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(responses={200: PlanSerializer(many=True)})
    def get(self, request):
        return Response(PlanSerializer(Plan.objects.all(), many=True).data)

    @extend_schema(request=PlanSerializer, responses={201: PlanSerializer})
    def post(self, request):
        data = PlanSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        plan = data.save()
        audit.record("plan.created", actor=request.user, obj=plan, request=request)
        return Response(PlanSerializer(plan).data, status=status.HTTP_201_CREATED)


class AdminSubscriptionView(APIView):
    permission_classes = [IsSuperAdmin]

    @extend_schema(request=SubscriptionWriteSerializer, responses={200: SubscriptionSerializer})
    def put(self, request, business_id):
        data = SubscriptionWriteSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        subscription = services.set_subscription(
            actor=request.user, business_id=business_id, request=request, **data.validated_data
        )
        return Response(SubscriptionSerializer(subscription).data)
