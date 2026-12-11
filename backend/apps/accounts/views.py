from django.middleware.csrf import get_token
from django.utils.decorators import method_decorator
from django.views.decorators.csrf import csrf_protect, ensure_csrf_cookie
from drf_spectacular.utils import extend_schema
from rest_framework import status
from rest_framework.permissions import AllowAny
from rest_framework.response import Response
from rest_framework.views import APIView

from . import services
from .serializers import (
    LoginSerializer,
    PasswordResetConfirmSerializer,
    PhoneSerializer,
    RegisterSerializer,
    TotpCodeSerializer,
    UserSerializer,
    VerifyPhoneSerializer,
)

# DRF only checks CSRF for logged-in users, so views open to anonymous visitors
# apply Django's CSRF check explicitly (login CSRF protection).
csrf_protected = method_decorator(csrf_protect, name="dispatch")


@method_decorator(ensure_csrf_cookie, name="dispatch")
class CsrfView(APIView):
    """Sets the CSRF cookie; the dashboard calls this once before any POST."""

    permission_classes = [AllowAny]
    authentication_classes = []

    @extend_schema(responses={200: dict})
    def get(self, request):
        return Response({"csrf_token": get_token(request)})


@csrf_protected
class RegisterView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=RegisterSerializer, responses={201: UserSerializer})
    def post(self, request):
        data = RegisterSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.register_user(**data.validated_data, request=request)
        return Response(UserSerializer(user).data, status=status.HTTP_201_CREATED)


@csrf_protected
class RequestPhoneCodeView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=PhoneSerializer, responses={202: None})
    def post(self, request):
        data = PhoneSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_phone_verification(data.validated_data["phone"])
        return Response({"status": "sent_if_eligible"}, status=status.HTTP_202_ACCEPTED)


@csrf_protected
class VerifyPhoneView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=VerifyPhoneSerializer, responses={200: UserSerializer})
    def post(self, request):
        data = VerifyPhoneSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.verify_phone(**data.validated_data, request=request)
        return Response(UserSerializer(user).data)


@csrf_protected
class LoginView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=LoginSerializer, responses={200: UserSerializer})
    def post(self, request):
        data = LoginSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        user = services.login_user(request=request, **data.validated_data)
        return Response(UserSerializer(user).data)


class LogoutView(APIView):
    @extend_schema(request=None, responses={204: None})
    def post(self, request):
        services.logout_user(request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class MeView(APIView):
    @extend_schema(responses={200: UserSerializer})
    def get(self, request):
        return Response(UserSerializer(request.user).data)


@csrf_protected
class PasswordResetRequestView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=PhoneSerializer, responses={202: None})
    def post(self, request):
        data = PhoneSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.request_password_reset(data.validated_data["phone"])
        return Response({"status": "sent_if_eligible"}, status=status.HTTP_202_ACCEPTED)


@csrf_protected
class PasswordResetConfirmView(APIView):
    permission_classes = [AllowAny]

    @extend_schema(request=PasswordResetConfirmSerializer, responses={204: None})
    def post(self, request):
        data = PasswordResetConfirmSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.confirm_password_reset(**data.validated_data, request=request)
        return Response(status=status.HTTP_204_NO_CONTENT)


class TotpSetupView(APIView):
    @extend_schema(request=None, responses={200: dict})
    def post(self, request):
        return Response(services.start_totp_setup(request.user, request=request))


class TotpConfirmView(APIView):
    @extend_schema(request=TotpCodeSerializer, responses={200: UserSerializer})
    def post(self, request):
        data = TotpCodeSerializer(data=request.data)
        data.is_valid(raise_exception=True)
        services.confirm_totp_setup(
            request=request, user=request.user, code=data.validated_data["code"]
        )
        request.user.refresh_from_db()
        return Response(UserSerializer(request.user).data)
