from django.contrib.auth.base_user import AbstractBaseUser, BaseUserManager
from django.db import models
from django.db.models import Q

from apps.core.models import TimeStampedModel, UUIDModel

E164_REGEX = r"^\+[1-9][0-9]{7,14}$"


class UserManager(BaseUserManager):
    use_in_migrations = True

    def create_user(self, phone: str, password: str | None = None, **extra):
        if not phone:
            raise ValueError("Users must have a phone number")
        email = extra.pop("email", None)
        user = self.model(phone=phone, email=email.lower() if email else None, **extra)
        user.set_password(password)
        user.save(using=self._db)
        return user

    def create_super_admin(self, phone: str, password: str, **extra):
        extra.setdefault("platform_role", User.PlatformRole.SUPER_ADMIN)
        return self.create_user(phone, password, **extra)


class User(AbstractBaseUser, TimeStampedModel):
    """A person who signs in to a dashboard. Customers buying Wi-Fi are not users."""

    class PlatformRole(models.TextChoices):
        NONE = "none", "None"
        SUPER_ADMIN = "super_admin", "Super Administrator"
        SUPPORT = "support", "Support Administrator"

    phone = models.CharField(max_length=16, unique=True)
    email = models.EmailField(max_length=254, null=True, blank=True, unique=True)
    full_name = models.CharField(max_length=150)
    platform_role = models.CharField(
        max_length=16, choices=PlatformRole.choices, default=PlatformRole.NONE
    )
    is_active = models.BooleanField(default=True)
    phone_verified_at = models.DateTimeField(null=True, blank=True)
    email_verified_at = models.DateTimeField(null=True, blank=True)

    objects = UserManager()

    USERNAME_FIELD = "phone"
    REQUIRED_FIELDS = ["full_name"]

    class Meta:
        db_table = "users"
        constraints = [
            models.CheckConstraint(condition=Q(phone__regex=E164_REGEX), name="users_phone_e164"),
            models.CheckConstraint(
                condition=Q(platform_role__in=["none", "super_admin", "support"]),
                name="users_platform_role_valid",
            ),
        ]

    def __str__(self) -> str:
        return self.full_name or self.phone

    @property
    def is_super_admin(self) -> bool:
        return self.platform_role == self.PlatformRole.SUPER_ADMIN

    @property
    def is_platform_admin(self) -> bool:
        return self.platform_role in {self.PlatformRole.SUPER_ADMIN, self.PlatformRole.SUPPORT}

    @property
    def two_factor_enabled(self) -> bool:
        device = getattr(self, "totp_device", None)
        return bool(device and device.confirmed_at)


class OneTimeCode(UUIDModel):
    """A 6-digit code sent by SMS. Only a keyed hash is stored (SDD 10.1)."""

    class Purpose(models.TextChoices):
        VERIFY_PHONE = "verify_phone", "Verify phone"
        RESET_PASSWORD = "reset_password", "Reset password"

    phone = models.CharField(max_length=16)
    purpose = models.CharField(max_length=16, choices=Purpose.choices)
    code_hash = models.CharField(max_length=64)
    expires_at = models.DateTimeField()
    attempts = models.PositiveSmallIntegerField(default=0)
    consumed_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        db_table = "otp_codes"
        constraints = [
            models.CheckConstraint(
                condition=Q(purpose__in=["verify_phone", "reset_password"]),
                name="otp_purpose_valid",
            ),
        ]
        indexes = [
            models.Index(fields=["phone", "purpose", "-created_at"], name="otp_lookup"),
        ]


class TotpDevice(TimeStampedModel):
    """An authenticator-app secret (encrypted). Confirmed once the user proves a code."""

    user = models.OneToOneField(User, on_delete=models.CASCADE, related_name="totp_device")
    secret_enc = models.TextField()
    confirmed_at = models.DateTimeField(null=True, blank=True)
    last_used_timecode = models.BigIntegerField(null=True, blank=True)

    class Meta:
        db_table = "totp_devices"
