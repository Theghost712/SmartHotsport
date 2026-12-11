from rest_framework.permissions import BasePermission

from apps.core.exceptions import ServiceError

MFA_SESSION_KEY = "mfa_verified"


def session_mfa_verified(request) -> bool:
    return bool(request.session.get(MFA_SESSION_KEY))


class IsSuperAdmin(BasePermission):
    """Super Administrator who signed in with two-factor in this session (FR-132)."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated and user.is_super_admin):
            return False
        if not session_mfa_verified(request):
            raise ServiceError(
                "mfa_required",
                "Sign in with two-factor authentication to use admin features.",
                status_code=403,
            )
        return True


class IsPlatformStaff(BasePermission):
    """Super or Support Administrator with two-factor in this session (support tickets)."""

    def has_permission(self, request, view) -> bool:
        user = request.user
        if not (user and user.is_authenticated and user.is_platform_admin):
            return False
        if not session_mfa_verified(request):
            raise ServiceError(
                "mfa_required",
                "Sign in with two-factor authentication to use admin features.",
                status_code=403,
            )
        return True
