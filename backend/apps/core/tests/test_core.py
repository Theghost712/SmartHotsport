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
