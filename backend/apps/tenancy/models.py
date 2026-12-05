from django.conf import settings
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel


class TenantScopeError(RuntimeError):
    """Raised when tenant-owned data is queried without a business filter (NFR-040)."""


class TenantManager(models.Manager):
    """``Model.objects`` for tenant-owned tables: refuses unscoped queries.

    Use ``Model.objects.for_business(business)``. Code that genuinely needs every
    tenant (platform admin reports, system jobs) uses ``Model.all_objects`` on purpose,
    which is easy to spot in review.
    """

    def get_queryset(self):
        raise TenantScopeError(
            f"{self.model.__name__}.objects needs a business: use .for_business(business)"
        )

    def for_business(self, business):
        business_id = getattr(business, "pk", business)
        return super().get_queryset().filter(business_id=business_id)

    def create(self, **kwargs):
        # Creating a row is always scoped: the row itself names its business.
        if kwargs.get("business") is None and kwargs.get("business_id") is None:
            raise TenantScopeError(f"{self.model.__name__} must be created with a business")
        return super().get_queryset().create(**kwargs)


class TenantScopedModel(TimeStampedModel):
    """Base for every table owned by one business. Subclasses define ``business``."""

    all_objects = models.Manager()
    objects = TenantManager()

    class Meta:
        abstract = True
        default_manager_name = "all_objects"
        base_manager_name = "all_objects"


class Business(TimeStampedModel):
    """A hotspot business: the tenant."""

    class Status(models.TextChoices):
        PENDING = "pending", "Pending approval"
        ACTIVE = "active", "Active"
        SUSPENDED = "suspended", "Suspended"
        DEACTIVATED = "deactivated", "Deactivated"

    name = models.CharField(max_length=120)
    slug = models.SlugField(max_length=80, unique=True)
    status = models.CharField(max_length=12, choices=Status.choices, default=Status.PENDING)
    status_reason = models.CharField(max_length=255, blank=True)
    # Portal branding (FR-069): the one accent colour on the customer pages.
    portal_color = models.CharField(max_length=7, default="#0E7C66")
    # Re-encoded PNG, at most 480 x 160 (FR-069, SDD 10.5); served by the portal.
    logo_png = models.BinaryField(null=True, blank=True, editable=False)
    logo_updated_at = models.DateTimeField(null=True, blank=True)
    phone = models.CharField(max_length=16)
    email = models.EmailField(max_length=254, blank=True)
    tcra_licence_no = models.CharField(max_length=64, blank=True)
    tcra_licence_type = models.CharField(max_length=64, blank=True)
    tcra_licence_expiry = models.DateField(null=True, blank=True)
    dpa_accepted_at = models.DateTimeField()
    approved_at = models.DateTimeField(null=True, blank=True)
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        null=True,
        blank=True,
        related_name="+",
    )

    class Meta:
        db_table = "businesses"
        constraints = [
            models.CheckConstraint(
                condition=Q(portal_color__regex=r"^#[0-9A-Fa-f]{6}$"),
                name="businesses_portal_color_hex",
            ),
            models.CheckConstraint(
                condition=Q(status__in=["pending", "active", "suspended", "deactivated"]),
                name="businesses_status_valid",
            ),
            models.CheckConstraint(
                condition=Q(phone__regex=r"^\+[1-9][0-9]{7,14}$"), name="businesses_phone_e164"
            ),
            models.CheckConstraint(
                condition=~Q(status="active") | Q(approved_at__isnull=False),
                name="businesses_active_has_approval",
            ),
        ]

    def __str__(self) -> str:
        return self.name

    @property
    def accepts_changes(self) -> bool:
        """Suspended and deactivated businesses cannot change anything (BR-013)."""
        return self.status in {self.Status.PENDING, self.Status.ACTIVE}


class BusinessMember(TenantScopedModel):
    """A user's role in one business. A user can belong to several (FR-133)."""

    class Role(models.TextChoices):
        OWNER = "owner", "Owner"
        MANAGER = "manager", "Manager"
        CASHIER = "cashier", "Cashier"
        VIEWER = "viewer", "Viewer"

    business = models.ForeignKey(Business, on_delete=models.PROTECT, related_name="members")
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.PROTECT, related_name="memberships"
    )
    role = models.CharField(max_length=8, choices=Role.choices)

    class Meta(TenantScopedModel.Meta):
        db_table = "business_members"
        constraints = [
            models.UniqueConstraint(fields=["business", "user"], name="business_members_unique"),
            models.CheckConstraint(
                condition=Q(role__in=["owner", "manager", "cashier", "viewer"]),
                name="business_members_role_valid",
            ),
        ]
        indexes = [models.Index(fields=["user"], name="business_members_user")]

    def __str__(self) -> str:
        return f"{self.user_id} as {self.role} in {self.business_id}"
