"""Per-request business access (SDD 10.3).

Every endpoint under ``/api/v1/businesses/{business_id}/`` inherits
``BusinessScopedAPIView``. It runs before the method handler, so a non-member gets
404 for every method, and a member whose role is not allowed gets 403.
"""

from rest_framework.exceptions import NotFound, PermissionDenied
from rest_framework.permissions import SAFE_METHODS
from rest_framework.views import APIView

from apps.core.exceptions import ServiceError

from .models import BusinessMember

Role = BusinessMember.Role
ALL_ROLES = frozenset(Role.values)


def resolve_membership(user, business_id) -> BusinessMember:
    membership = (
        BusinessMember.objects.for_business(business_id)
        .select_related("business")
        .filter(user=user)
        .first()
    )
    if membership is None:
        # 404, not 403: an outsider learns nothing about whether the business exists.
        raise NotFound("Business not found.")
    return membership


class BusinessScopedAPIView(APIView):
    #: HTTP method -> roles allowed. A method missing here is open to no role.
    allowed_roles: dict[str, frozenset[str]] = {}
    #: Writes a pending business may make before approval (profile and staff set-up).
    writable_while_pending: bool = False

    membership: BusinessMember

    def initial(self, request, *args, **kwargs):
        super().initial(request, *args, **kwargs)  # authentication first: 401 before 404
        self.membership = resolve_membership(request.user, kwargs["business_id"])
        self.business = self.membership.business
        roles = self.allowed_roles.get(request.method)
        if request.method == "HEAD":
            roles = self.allowed_roles.get("GET")
        if request.method == "OPTIONS":
            roles = ALL_ROLES
        if roles is None or self.membership.role not in roles:
            raise PermissionDenied("Your role does not allow this action.")
        if request.method not in SAFE_METHODS:
            self._check_business_accepts_writes()

    def _check_business_accepts_writes(self) -> None:
        status = self.business.status
        if status in {self.business.Status.SUSPENDED, self.business.Status.DEACTIVATED}:
            raise ServiceError(
                "business_inactive",
                f"This business is {status} and cannot be changed.",
                status_code=403,
            )
        if status == self.business.Status.PENDING and not self.writable_while_pending:
            raise ServiceError(
                "business_pending",
                "This business is waiting for approval.",
                status_code=403,
            )
