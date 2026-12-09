"""Django settings for SmartHotspot.

All deployment-specific values come from environment variables. See
``backend/.env.example`` for the full list.
"""

import os
from pathlib import Path

from django.core.exceptions import ImproperlyConfigured

BASE_DIR = Path(__file__).resolve().parent.parent


# A variable that is set but empty (``NAME=`` in an env file) counts as unset, so a
# blank line copied from .env.example keeps the default instead of replacing it.
def env(name: str, default: str | None = None) -> str | None:
    value = os.environ.get(name)
    if value is None or not value.strip():
        return default
    return value


def env_bool(name: str, default: bool = False) -> bool:
    value = env(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


def env_list(name: str, default: str = "") -> list[str]:
    raw = env(name, default) or ""
    return [item.strip() for item in raw.split(",") if item.strip()]


# development | test | production
DJANGO_ENV = env("DJANGO_ENV", "development")
IS_PRODUCTION = DJANGO_ENV == "production"

DEBUG = env_bool("DJANGO_DEBUG", default=not IS_PRODUCTION)

SECRET_KEY = env("DJANGO_SECRET_KEY")
if not SECRET_KEY:
    if IS_PRODUCTION:
        raise ImproperlyConfigured("DJANGO_SECRET_KEY must be set in production")
    SECRET_KEY = "dev-only-insecure-secret-key-change-me"  # noqa: S105

ALLOWED_HOSTS = env_list("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver")
CSRF_TRUSTED_ORIGINS = env_list("DJANGO_CSRF_TRUSTED_ORIGINS")

INSTALLED_APPS = [
    "django.contrib.auth",
    "django.contrib.contenttypes",
    "django.contrib.sessions",
    "django.contrib.staticfiles",
    "rest_framework",
    "drf_spectacular",
    "apps.core",
    "apps.accounts",
    "apps.audit",
    "apps.notifications",
    "apps.tenancy",
    "apps.locations",
    "apps.catalog",
    "apps.vouchers",
    "apps.devices",
    "apps.radius",
    "apps.portal",
    "apps.customers",
    "apps.ledger",
    "apps.payments",
    "apps.subscriptions",
    "apps.reporting",
    "apps.retention",
    "apps.monitoring",
    "apps.incidents",
    "apps.support",
]

MIDDLEWARE = [
    "django.middleware.security.SecurityMiddleware",
    "apps.core.middleware.RequestIdMiddleware",
    "apps.core.middleware.ApiSecurityHeadersMiddleware",
    "django.contrib.sessions.middleware.SessionMiddleware",
    "django.middleware.common.CommonMiddleware",
    "django.middleware.csrf.CsrfViewMiddleware",
    "django.contrib.auth.middleware.AuthenticationMiddleware",
    "apps.accounts.middleware.IdleSessionTimeoutMiddleware",
    "django.middleware.clickjacking.XFrameOptionsMiddleware",
]

ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

TEMPLATES = [
    {
        "BACKEND": "django.template.backends.django.DjangoTemplates",
        "DIRS": [],
        "APP_DIRS": True,
        "OPTIONS": {
            "context_processors": [
                "django.template.context_processors.request",
                "django.contrib.auth.context_processors.auth",
            ],
        },
    },
]

DATABASES = {
    "default": {
        "ENGINE": "django.db.backends.postgresql",
        "NAME": env("DB_NAME", "smarthotspot"),
        "USER": env("DB_USER", "smarthotspot"),
        "PASSWORD": env("DB_PASSWORD", "smarthotspot"),
        "HOST": env("DB_HOST", "localhost"),
        "PORT": env("DB_PORT", "5432"),
        "CONN_MAX_AGE": 60,
        "ATOMIC_REQUESTS": False,
    }
}

REDIS_URL = env("REDIS_URL")
if REDIS_URL:
    CACHES = {
        "default": {
            "BACKEND": "django.core.cache.backends.redis.RedisCache",
            "LOCATION": REDIS_URL,
        }
    }
else:
    CACHES = {"default": {"BACKEND": "django.core.cache.backends.locmem.LocMemCache"}}

AUTH_USER_MODEL = "accounts.User"

PASSWORD_HASHERS = [
    "django.contrib.auth.hashers.Argon2PasswordHasher",
    "django.contrib.auth.hashers.PBKDF2PasswordHasher",
]
if DJANGO_ENV == "test":
    # Fast hashing keeps the test suite quick; never used outside tests.
    PASSWORD_HASHERS = ["django.contrib.auth.hashers.MD5PasswordHasher"]

AUTH_PASSWORD_VALIDATORS = [
    {
        "NAME": "django.contrib.auth.password_validation.MinimumLengthValidator",
        "OPTIONS": {"min_length": 10},
    },
    {"NAME": "django.contrib.auth.password_validation.CommonPasswordValidator"},
    {"NAME": "django.contrib.auth.password_validation.NumericPasswordValidator"},
]

# Sessions: 12 hours absolute, 2 hours idle (SDD 10.1).
SESSION_COOKIE_AGE = 12 * 60 * 60
SESSION_IDLE_TIMEOUT_SECONDS = 2 * 60 * 60
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = IS_PRODUCTION
CSRF_COOKIE_SECURE = IS_PRODUCTION
CSRF_COOKIE_SAMESITE = "Lax"

SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
if IS_PRODUCTION:
    SECURE_PROXY_SSL_HEADER = ("HTTP_X_FORWARDED_PROTO", "https")
    SECURE_SSL_REDIRECT = True
    # Probes call these over the private network or WireGuard, not through Nginx TLS.
    SECURE_REDIRECT_EXEMPT = [r"^healthz$", r"^metrics$"]
    SECURE_HSTS_SECONDS = 31536000
    SECURE_HSTS_INCLUDE_SUBDOMAINS = True

LANGUAGE_CODE = "en"
LANGUAGES = [("en", "English"), ("sw", "Kiswahili")]
TIME_ZONE = "Africa/Dar_es_Salaam"
USE_I18N = True
USE_TZ = True

STATIC_URL = "static/"
STATIC_ROOT = BASE_DIR / "staticfiles"
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"

REST_FRAMEWORK = {
    "DEFAULT_AUTHENTICATION_CLASSES": [
        "apps.core.authentication.SessionAuthentication401",
    ],
    "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"],
    "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"],
    "DEFAULT_PARSER_CLASSES": ["rest_framework.parsers.JSONParser"],
    "EXCEPTION_HANDLER": "apps.core.exceptions.api_exception_handler",
    "DEFAULT_SCHEMA_CLASS": "drf_spectacular.openapi.AutoSchema",
    "UNAUTHENTICATED_USER": "django.contrib.auth.models.AnonymousUser",
}

SPECTACULAR_SETTINGS = {
    "TITLE": "SmartHotspot API",
    "DESCRIPTION": "Multi-tenant hotspot management and voucher sales platform.",
    "VERSION": "0.1.0",
    "SERVE_INCLUDE_SCHEMA": False,
    "ENUM_NAME_OVERRIDES": {
        "BusinessStatusEnum": "apps.tenancy.models.Business.Status",
        "LocationStatusEnum": "apps.locations.models.Location.Status",
        "PackageStatusEnum": "apps.catalog.models.Package.Status",
        "DeviceStatusEnum": "apps.devices.models.NetworkDevice.Status",
        "VoucherStatusEnum": "apps.vouchers.models.Voucher.Status",
        "PackageWriteStatusEnum": [("active", "active"), ("inactive", "inactive")],
        "PaymentStatusEnum": "apps.payments.models.Payment.Status",
        "RefundStatusEnum": "apps.payments.models.Refund.Status",
        "MerchantAccountStatusEnum": "apps.payments.models.MerchantAccount.Status",
        "ReconciliationRunStatusEnum": "apps.payments.models.ReconciliationRun.Status",
        "ReconciliationItemStatusEnum": "apps.payments.models.ReconciliationItem.Status",
        "IncidentStatusEnum": "apps.incidents.models.SecurityIncident.Status",
        "TicketStatusEnum": "apps.support.models.Ticket.Status",
    },
}

# --- SmartHotspot settings -------------------------------------------------

# Encryption keys for secrets at rest (SDD 10.4), as "key_id:base64key" pairs.
# The first key encrypts; all keys can decrypt, which allows rotation.
_DEV_ENCRYPTION_KEY = "dev:MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="
SMARTHOTSPOT_ENCRYPTION_KEYS = env_list(
    "SMARTHOTSPOT_ENCRYPTION_KEYS", "" if IS_PRODUCTION else _DEV_ENCRYPTION_KEY
)
if IS_PRODUCTION and not SMARTHOTSPOT_ENCRYPTION_KEYS:
    raise ImproperlyConfigured("SMARTHOTSPOT_ENCRYPTION_KEYS must be set in production")

SMARTHOTSPOT_DEFAULT_REGION = "TZ"

# One-time codes (SDD 10.1).
OTP_LENGTH = 6
OTP_TTL_SECONDS = 10 * 60
OTP_MAX_ATTEMPTS = 5
OTP_SEND_LIMIT = 3
OTP_SEND_WINDOW_SECONDS = 60 * 60

# Login throttling (SDD 10.1, 10.6).
LOGIN_FAILURE_LIMIT = 10
LOGIN_FAILURE_WINDOW_SECONDS = 15 * 60

TOTP_ISSUER = "SmartHotspot"

NOTIFICATIONS_BACKEND = env(
    "NOTIFICATIONS_BACKEND",
    "apps.notifications.backends.LocMemBackend"
    if DJANGO_ENV == "test"
    else "apps.notifications.backends.ConsoleBackend",
)

# --- Background jobs (SDD 11) ------------------------------------------------

CELERY_BROKER_URL = env("CELERY_BROKER_URL", REDIS_URL or "redis://localhost:6379/1")
CELERY_TASK_ACKS_LATE = True  # a crashed worker's task is retried (SDD 11.2)
CELERY_WORKER_PREFETCH_MULTIPLIER = 1
CELERY_TASK_IGNORE_RESULT = True
CELERY_TIMEZONE = TIME_ZONE
CELERY_TASK_ALWAYS_EAGER = DJANGO_ENV == "test"

# --- Network: WireGuard, RADIUS and routers (SDD 6.4) ------------------------

# Public URL of the captive portal, also put in every router's walled garden.
PORTAL_BASE_URL = env("PORTAL_BASE_URL", "http://localhost:8000").rstrip("/")
# Hosts (and optional fixed IP addresses) routers must reach before login.
PORTAL_WALLED_GARDEN_HOSTS = env_list("PORTAL_WALLED_GARDEN_HOSTS")
PORTAL_WALLED_GARDEN_IPS = env_list("PORTAL_WALLED_GARDEN_IPS")

WIREGUARD_SERVERS = [
    {
        "number": 1,
        "network": "10.88.0.0/16",
        "address": "10.88.0.1",
        "endpoint": env("WG_SERVER1_ENDPOINT", "server1.example.invalid"),
        "port": int(env("WG_SERVER1_PORT", "51820")),
        "public_key": env("WG_SERVER1_PUBLIC_KEY", ""),
    },
    {
        "number": 2,
        "network": "10.89.0.0/16",
        "address": "10.89.0.1",
        "endpoint": env("WG_SERVER2_ENDPOINT", "server2.example.invalid"),
        "port": int(env("WG_SERVER2_PORT", "51820")),
        "public_key": env("WG_SERVER2_PUBLIC_KEY", ""),
    },
]
WIREGUARD_KEEPALIVE_SECONDS = 25

# Key that FreeRADIUS and Django share to read router RADIUS secrets, which are
# stored with pgcrypto because FreeRADIUS must read them (docs/adr/0001).
RADIUS_SECRET_KEY = env("RADIUS_SECRET_KEY", "" if IS_PRODUCTION else "dev-radius-secret-key")
if IS_PRODUCTION and not RADIUS_SECRET_KEY:
    raise ImproperlyConfigured("RADIUS_SECRET_KEY must be set in production")

RADIUS_COA_PORT = 1700  # RouterOS default for Disconnect and CoA (SDD 6.4)
ROUTEROS_API_PORT = 8728
ROUTEROS_API_USER = "smarthotspot"
DEVICE_SETUP_TOKEN_TTL_SECONDS = 24 * 60 * 60
DEVICE_OFFLINE_AFTER_MISSES = 3
# "fake" replaces router calls with an in-memory driver (tests and local demos).
DEVICE_DRIVER_MODE = env("DEVICE_DRIVER_MODE", "fake" if DJANGO_ENV == "test" else "live")

# Sessions (SDD 6.3).
RADIUS_INTERIM_SECONDS = 5 * 60
RADIUS_STALE_AFTER_SECONDS = 15 * 60

# --- Payments (SDD 7.1 to 7.5, 8.4, 8.5) ----------------------------------------
# Adapters switched on, by the name used in webhook URLs and merchant accounts. The
# fake provider is for tests, demos and the lab; production lists only real adapters.
_DEFAULT_PROVIDERS = "" if IS_PRODUCTION else "fake=apps.payments.providers.fake.FakeProvider"
PAYMENT_PROVIDERS = dict(
    item.split("=", 1) for item in env_list("PAYMENT_PROVIDERS", _DEFAULT_PROVIDERS) if item
)
FAKE_PROVIDER_SECRET = env("FAKE_PROVIDER_SECRET", "dev-fake-provider-secret")

# AzamPay (docs/adr/0002). Switch it on with
# PAYMENT_PROVIDERS=azampay=apps.payments.providers.azampay.AzamPayProvider.
AZAMPAY_ENVIRONMENT = env("AZAMPAY_ENVIRONMENT", "sandbox")
_AZAMPAY_URLS = {
    "sandbox": ("https://authenticator-sandbox.azampay.co.tz", "https://sandbox.azampay.co.tz"),
    "production": ("https://authenticator.azampay.co.tz", "https://checkout.azampay.co.tz"),
}
if AZAMPAY_ENVIRONMENT not in _AZAMPAY_URLS:
    raise ImproperlyConfigured("AZAMPAY_ENVIRONMENT must be 'sandbox' or 'production'")
# The AzamPay portal shows the exact URLs for an app; set these if they differ.
AZAMPAY_AUTH_URL = env("AZAMPAY_AUTH_URL", _AZAMPAY_URLS[AZAMPAY_ENVIRONMENT][0]).rstrip("/")
AZAMPAY_CHECKOUT_URL = env("AZAMPAY_CHECKOUT_URL", _AZAMPAY_URLS[AZAMPAY_ENVIRONMENT][1]).rstrip(
    "/"
)
# AzamPay "provider" names the portal may sell through: Airtel, Tigo, Halopesa, Mpesa.
AZAMPAY_OPERATORS = env_list("AZAMPAY_OPERATORS", "Airtel,Tigo,Halopesa,Mpesa")
AZAMPAY_TIMEOUT_SECONDS = int(env("AZAMPAY_TIMEOUT_SECONDS", "20"))
# Secret behind each business's callback URL token. Changing it changes every URL.
AZAMPAY_CALLBACK_SECRET = env(
    "AZAMPAY_CALLBACK_SECRET", "" if IS_PRODUCTION else "dev-azampay-callback-secret"
)
AZAMPAY_CALLBACK_BASE_URL = env("AZAMPAY_CALLBACK_BASE_URL", PORTAL_BASE_URL).rstrip("/")
# AzamPay's RSA public key (PEM). When set, every callback must carry a valid signature.
AZAMPAY_CALLBACK_PUBLIC_KEY = env("AZAMPAY_CALLBACK_PUBLIC_KEY", "")
AZAMPAY_CALLBACK_SIGNATURE_HASH = env("AZAMPAY_CALLBACK_SIGNATURE_HASH", "sha256")
if "azampay" in PAYMENT_PROVIDERS and IS_PRODUCTION and not AZAMPAY_CALLBACK_SECRET:
    raise ImproperlyConfigured("AZAMPAY_CALLBACK_SECRET must be set when AzamPay is enabled")
PAYMENT_TIMEOUT_SECONDS = 5 * 60  # SDD 7.3: Pending over 5 minutes becomes Expired
PAYMENT_START_LIMIT = 5  # per 10 minutes per device and per number (SDD 10.6)
ACTIVATION_FIRST_CHECK_SECONDS = 15
ACTIVATION_RETRY_SECONDS = 30
ACTIVATION_GIVE_UP_SECONDS = 10 * 60
PRIVACY_POLICY_VERSION = env("PRIVACY_POLICY_VERSION", "2026-12")
# FR-129: when true, a business with no subscription cannot sell online.
SUBSCRIPTION_REQUIRED = env_bool("SUBSCRIPTION_REQUIRED", False)

# --- Monitoring (SDD 11.3) -------------------------------------------------------
# /metrics answers only with this bearer token (Prometheus scrape over the tunnel).
METRICS_TOKEN = env("METRICS_TOKEN", "" if IS_PRODUCTION else "dev-metrics-token")

LOGGING = {
    "version": 1,
    "disable_existing_loggers": False,
    "filters": {"request_id": {"()": "apps.core.logging.RequestIdFilter"}},
    "formatters": {"json": {"()": "apps.core.logging.JsonFormatter"}},
    "handlers": {
        "console": {
            "class": "logging.StreamHandler",
            "formatter": "json",
            "filters": ["request_id"],
        }
    },
    "root": {"handlers": ["console"], "level": env("LOG_LEVEL", "INFO")},
    "loggers": {
        "django.db.backends": {"level": "WARNING"},
    },
}
