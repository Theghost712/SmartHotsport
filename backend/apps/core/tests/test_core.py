import pytest
from django.test import override_settings

from apps.core import crypto, ratelimit
from apps.core.exceptions import ServiceError
from apps.core.phone import mask_phone, normalize_phone

NEW_KEY = "k2:" + "AQIDBAUGBwgJCgsMDQ4PEBESExQVFhcYGRobHB0eHyA="  # 32 bytes, base64
OLD_KEY = "dev:MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY="


class TestCrypto:
    def test_round_trip(self):
        token = crypto.encrypt("router-secret", context="device:1")
        assert token.startswith("dev$")
        assert "router-secret" not in token
        assert crypto.decrypt(token, context="device:1") == "router-secret"

    def test_same_plaintext_encrypts_differently(self):
        assert crypto.encrypt("x", context="c") != crypto.encrypt("x", context="c")

    def test_value_moved_to_another_context_fails(self):
        token = crypto.encrypt("router-secret", context="device:1")
        with pytest.raises(crypto.DecryptionError):
            crypto.decrypt(token, context="device:2")

    def test_tampered_value_fails(self):
        token = crypto.encrypt("router-secret", context="c")
        tampered = token[:-4] + ("AAAA" if not token.endswith("AAAA") else "BBBB")
        with pytest.raises(crypto.DecryptionError):
            crypto.decrypt(tampered, context="c")

    def test_rotation_new_key_encrypts_old_key_still_decrypts(self):
        old_token = crypto.encrypt("secret", context="c")
        with override_settings(SMARTHOTSPOT_ENCRYPTION_KEYS=[NEW_KEY, OLD_KEY]):
            assert crypto.encrypt("secret", context="c").startswith("k2$")
            assert crypto.decrypt(old_token, context="c") == "secret"


class TestPhone:
    @pytest.mark.parametrize(
        "raw", ["0754 123 456", "+255754123456", "255754123456", "(0754) 123-456"]
    )
    def test_tanzanian_formats_normalise_to_e164(self, raw):
        assert normalize_phone(raw) == "+255754123456"

    @pytest.mark.parametrize("raw", ["", "12", "hello", "+25575412"])
    def test_invalid_numbers_are_rejected(self, raw):
        with pytest.raises(ServiceError) as exc:
            normalize_phone(raw)
        assert exc.value.code == "invalid_phone"

    def test_mask_keeps_last_three_digits(self):
        assert mask_phone("+255754123456") == "***456"


class TestRateLimit:
    def test_counts_up_to_limit_then_limits(self):
        for _ in range(3):
            ratelimit.increment("scope", "id", 60)
        assert ratelimit.is_limited("scope", "id", 3)
        assert not ratelimit.is_limited("scope", "other", 3)

    def test_reset_clears(self):
        ratelimit.increment("scope", "id", 60)
        ratelimit.reset("scope", "id")
        assert ratelimit.count("scope", "id") == 0


@pytest.mark.django_db
class TestHttp:
    def test_healthz_checks_database(self, client):
        response = client.get("/healthz")
        assert response.status_code == 200
        assert response.json() == {"status": "ok", "database": "up"}

    def test_request_id_is_generated_and_echoed(self, client):
        response = client.get("/healthz")
        assert len(response["X-Request-ID"]) == 32
        response = client.get("/healthz", HTTP_X_REQUEST_ID="trace-abc.1")
        assert response["X-Request-ID"] == "trace-abc.1"

    def test_unsafe_request_id_is_replaced(self, client):
        response = client.get("/healthz", HTTP_X_REQUEST_ID="bad id\nwith newline")
        assert response["X-Request-ID"] != "bad id\nwith newline"

    def test_errors_use_one_shape(self, api):
        response = api.get("/api/v1/auth/me")
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "not_authenticated"

    def test_openapi_schema_is_served(self, api):
        response = api.get("/api/schema/")
        assert response.status_code == 200


@pytest.mark.django_db
def test_api_responses_carry_strict_headers(client):
    response = client.get("/healthz")
    assert response["Content-Security-Policy"].startswith("default-src 'none'")
    assert response["Cache-Control"] == "no-store"
    assert response["X-Content-Type-Options"] == "nosniff"
    assert "camera=()" in response["Permissions-Policy"]


class TestEnvironmentSettings:
    """A blank line copied from .env.example must keep the default (local set-up)."""

    def test_blank_values_keep_the_default(self, monkeypatch):
        from config.settings import env, env_bool, env_list

        monkeypatch.setenv("SH_TEST_VALUE", "")
        monkeypatch.setenv("SH_TEST_SPACES", "   ")
        assert env("SH_TEST_VALUE", "fallback") == "fallback"
        assert env("SH_TEST_SPACES") is None
        assert env_list("SH_TEST_VALUE", "a, b") == ["a", "b"]
        assert env_bool("SH_TEST_VALUE", default=True) is True

    def test_set_values_win_and_are_not_trimmed(self, monkeypatch):
        from config.settings import env, env_bool, env_list

        monkeypatch.setenv("SH_TEST_VALUE", " pass word ")
        monkeypatch.setenv("SH_TEST_LIST", "k1:abc, k2:def")
        monkeypatch.setenv("SH_TEST_FLAG", "false")
        assert env("SH_TEST_VALUE", "fallback") == " pass word "
        assert env_list("SH_TEST_LIST", "x") == ["k1:abc", "k2:def"]
        assert env_bool("SH_TEST_FLAG", default=True) is False

    def test_example_env_file_starts_the_app_with_a_development_key(self):
        """Loading .env.example as is gives a working encryption key outside production."""
        import subprocess
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parents[3]
        values = {}
        for line in (backend / ".env.example").read_text().splitlines():
            if line and not line.startswith("#") and "=" in line:
                key, value = line.split("=", 1)
                values[key] = value
        code = (
            "import django, os; os.environ.setdefault('DJANGO_SETTINGS_MODULE', 'config.settings');"
            "django.setup(); from apps.core import crypto;"
            "print(crypto.decrypt(crypto.encrypt('ok', context='c'), context='c'))"
        )
        result = subprocess.run(  # noqa: S603 (fixed command, our own interpreter)
            [sys.executable, "-c", code],
            cwd=backend,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", **values},
            timeout=60,
        )
        assert result.returncode == 0, result.stderr[-500:]
        assert result.stdout.strip().endswith("ok")


class TestClientIp:
    """TrustedProxyClientIpMiddleware: X-Real-IP counts only from a trusted proxy."""

    @staticmethod
    def _seen(rf, *, peer, real_ip=None):
        from apps.core.middleware import TrustedProxyClientIpMiddleware

        seen = {}

        def view(request):
            seen["addr"] = request.META["REMOTE_ADDR"]
            return None

        headers = {"HTTP_X_REAL_IP": real_ip} if real_ip is not None else {}
        request = rf.get("/", **headers)
        request.META["REMOTE_ADDR"] = peer
        TrustedProxyClientIpMiddleware(view)(request)
        return seen["addr"]

    @override_settings(TRUSTED_PROXY_NETWORKS=["172.20.0.0/16"])
    def test_real_ip_used_from_trusted_proxy(self, rf):
        assert self._seen(rf, peer="172.20.0.5", real_ip="41.202.10.7") == "41.202.10.7"

    @override_settings(TRUSTED_PROXY_NETWORKS=["172.20.0.0/16"])
    def test_real_ip_ignored_from_untrusted_peer(self, rf):
        assert self._seen(rf, peer="10.10.0.9", real_ip="1.2.3.4") == "10.10.0.9"

    @override_settings(TRUSTED_PROXY_NETWORKS=["172.20.0.0/16"])
    def test_malformed_real_ip_is_ignored(self, rf):
        assert self._seen(rf, peer="172.20.0.5", real_ip="not-an-ip") == "172.20.0.5"

    @override_settings(TRUSTED_PROXY_NETWORKS=[])
    def test_nothing_changes_when_no_proxy_is_configured(self, rf):
        assert self._seen(rf, peer="172.20.0.5", real_ip="1.2.3.4") == "172.20.0.5"


class TestUuidParam:
    def test_valid_uuid_is_parsed(self):
        from apps.core.exceptions import uuid_param

        assert str(uuid_param("8f0e2a4c-1b2d-4e5f-9a6b-7c8d9e0f1a2b", "location_id")) == (
            "8f0e2a4c-1b2d-4e5f-9a6b-7c8d9e0f1a2b"
        )

    def test_bad_uuid_is_a_400_naming_the_parameter(self):
        from apps.core.exceptions import uuid_param

        with pytest.raises(ServiceError) as exc:
            uuid_param("not-a-uuid", "voucher_id")
        assert exc.value.status_code == 400
        assert "voucher_id" in exc.value.details


class TestProductionProxySetting:
    """Production must name Nginx's address, or every client shares one IP (see settings.py)."""

    BASE = {
        "DJANGO_ENV": "production",
        "DJANGO_SECRET_KEY": "x" * 50,
        "SMARTHOTSPOT_ENCRYPTION_KEYS": "k1:MDEyMzQ1Njc4OWFiY2RlZjAxMjM0NTY3ODlhYmNkZWY=",
        "RADIUS_SECRET_KEY": "abc123",
        "METRICS_TOKEN": "metrics-token",
    }

    def _import_settings(self, extra):
        import subprocess
        import sys
        from pathlib import Path

        backend = Path(__file__).resolve().parents[3]
        return subprocess.run(  # noqa: S603 (fixed command, our own interpreter)
            [sys.executable, "-c", "import config.settings"],
            cwd=backend,
            capture_output=True,
            text=True,
            env={"PATH": "/usr/bin:/bin", **self.BASE, **extra},
            timeout=60,
        )

    def test_production_refuses_to_start_without_a_proxy_address(self):
        result = self._import_settings({})
        assert result.returncode != 0
        assert "TRUSTED_PROXY_NETWORKS must be set in production" in result.stderr

    def test_production_starts_when_the_proxy_address_is_set(self):
        result = self._import_settings({"TRUSTED_PROXY_NETWORKS": "172.28.0.10/32"})
        assert result.returncode == 0, result.stderr[-500:]


class TestApiExceptionHandler:
    """Every API error has the one shape, including bugs and Django's own 404/403."""

    @staticmethod
    def _handle(exc):
        from apps.core.exceptions import api_exception_handler

        return api_exception_handler(exc, {})

    def test_unexpected_error_is_a_shaped_500_without_details(self):
        response = self._handle(RuntimeError("secret database detail"))
        assert response.status_code == 500
        body = response.data["error"]
        assert body["code"] == "internal_error"
        assert "secret database detail" not in str(response.data)
        assert body["details"] == {}

    def test_django_not_found_stays_a_404(self):
        from django.http import Http404

        response = self._handle(Http404("nope"))
        assert response.status_code == 404
        assert response.data["error"]["code"] == "not_found"

    def test_django_permission_denied_stays_a_403(self):
        from django.core.exceptions import PermissionDenied

        response = self._handle(PermissionDenied("nope"))
        assert response.status_code == 403
        assert response.data["error"]["code"] == "permission_denied"
