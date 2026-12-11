from drf_spectacular.utils import extend_schema
from rest_framework import serializers, status
from rest_framework.response import Response
from rest_framework.views import APIView

from apps.accounts.permissions import IsPlatformStaff
from apps.core.pagination import paginate
from apps.tenancy.access import BusinessScopedAPIView, Role

from . import services
from .models import Ticket, TicketMessage

STAFF = frozenset({Role.OWNER, Role.MANAGER})


class MessageSerializer(serializers.ModelSerializer):
    author_name = serializers.CharField(source="author.full_name", read_only=True)

    class Meta:
        model = TicketMessage
        fields = ["id", "author_name", "from_support", "body", "created_at"]


class TicketSerializer(serializers.ModelSerializer):
    business_name = serializers.CharField(source="business.name", read_only=True)
    opened_by_name = serializers.CharField(source="opened_by.full_name", read_only=True)

    class Meta:
        model = Ticket
        fields = [
            "id",
            "subject",
            "status",
            "business_id",
            "business_name",
            "opened_by_name",
            "created_at",
            "updated_at",
            "closed_at",
        ]


class TicketDetailSerializer(TicketSerializer):
    messages = MessageSerializer(many=True, read_only=True)

    class Meta(TicketSerializer.Meta):
        fields = [*TicketSerializer.Meta.fields, "messages"]


class OpenSerializer(serializers.Serializer):
    subject = serializers.CharField(max_length=160)
    body = serializers.CharField(max_length=4000)


class ReplySerializer(serializers.Serializer):
    body = serializers.CharField(max_length=4000)


class BusinessTicketsView(BusinessScopedAPIView):
    allowed_roles = {"GET": STAFF, "POST": STAFF}
    writable_while_pending = True

    @extend_schema(responses={200: TicketSerializer(many=True)})
    def get(self, request, business_id):
        rows = Ticket.objects.for_business(self.business).select_related("business", "opened_by")
        return paginate(self, rows, TicketSerializer, ordering="-updated_at")

    @extend_schema(request=OpenSerializer, responses={201: TicketDetailSerializer})
    def post(self, request, business_id):
        data = OpenSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ticket = services.open_ticket(
            actor=request.user, business=self.business, request=request, **data.validated_data
        )
        return Response(TicketDetailSerializer(ticket).data, status=status.HTTP_201_CREATED)


class BusinessTicketDetailView(BusinessScopedAPIView):
    allowed_roles = {"GET": STAFF, "POST": STAFF}
    writable_while_pending = True

    @extend_schema(responses={200: TicketDetailSerializer})
    def get(self, request, business_id, ticket_id):
        return Response(
            TicketDetailSerializer(services.get_for_business(self.business, ticket_id)).data
        )

    @extend_schema(
        operation_id="v1_businesses_tickets_reply",
        request=ReplySerializer,
        responses={200: TicketDetailSerializer},
    )
    def post(self, request, business_id, ticket_id):
        data = ReplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ticket = services.get_for_business(self.business, ticket_id)
        services.add_message(
            actor=request.user,
            ticket=ticket,
            from_support=False,
            request=request,
            **data.validated_data,
        )
        return Response(TicketDetailSerializer(ticket).data)


class AdminTicketsView(APIView):
    permission_classes = [IsPlatformStaff]

    @extend_schema(responses={200: TicketSerializer(many=True)})
    def get(self, request):
        rows = Ticket.all_objects.select_related("business", "opened_by")
        if value := request.query_params.get("status"):
            rows = rows.filter(status=value)
        return paginate(self, rows, TicketSerializer, ordering="-updated_at")


class AdminTicketDetailView(APIView):
    permission_classes = [IsPlatformStaff]

    @extend_schema(responses={200: TicketDetailSerializer})
    def get(self, request, ticket_id):
        return Response(TicketDetailSerializer(services.get_any(ticket_id)).data)

    @extend_schema(request=ReplySerializer, responses={200: TicketDetailSerializer})
    def post(self, request, ticket_id):
        data = ReplySerializer(data=request.data)
        data.is_valid(raise_exception=True)
        ticket = services.get_any(ticket_id)
        services.add_message(
            actor=request.user,
            ticket=ticket,
            from_support=True,
            request=request,
            **data.validated_data,
        )
        return Response(TicketDetailSerializer(ticket).data)


class AdminTicketCloseView(APIView):
    permission_classes = [IsPlatformStaff]

    @extend_schema(request=None, responses={200: TicketSerializer})
    def post(self, request, ticket_id):
        ticket = services.close(
            actor=request.user, ticket=services.get_any(ticket_id), request=request
        )
        return Response(TicketSerializer(ticket).data)
