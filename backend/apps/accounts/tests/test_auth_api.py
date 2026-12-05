from datetime import timedelta

import pytest
from django.utils import timezone
from rest_framework.test import APIClient

from apps.accounts.models import OneTimeCode, User
from apps.audit.models import AuditLog
from conftest import PASSWORD, enable_totp, login, next_phone, sent_codes

pytestmark = pytest.mark.django_db


def register(api, phone=None, **overrides):
    payload = {
        "phone": phone or next_phone(),
        "password": PASSWORD,
        "full_name": "Asha Juma",
        **overrides,
    }
    return api.post("/api/v1/auth/register", payload, format="json"), payload["phone"]


class TestRegistration:
    def test_register_creates_unverified_user_and_sends_code(self, api):
        response, phone = register(api, phone="0754 000 111")
        assert response.status_code == 201, response.json()
        body = response.json()
        assert body["phone"] == "+255754000111"
        assert body["phone_verified"] is False
        assert len(sent_codes("+255754000111")) == 1
        assert AuditLog.objects.filter(action="user.registered").count() == 1

    def test_duplicate_phone_is_rejected(self, api):
        register(api, phone="+255754000112")
        response, _ = register(api, phone="0754000112")
        assert response.status_code == 409
        assert response.json()["error"]["code"] == "phone_taken"

    def test_weak_password_is_rejected(self, api):
        response, _ = register(api, password="12345")
        assert response.status_code == 400
        assert response.json()["error"]["code"] == "weak_password"

    def test_invalid_phone_is_rejected(self, api):
        response, _ = register(api, phone="12")
        assert response.json()["error"]["code"] == "invalid_phone"

    def test_password_is_hashed(self, api):
        _, phone = register(api)
        user = User.objects.get(phone=phone)
        assert user.password != PASSWORD
        assert user.check_password(PASSWORD)


class TestPhoneVerification:
    def test_correct_code_verifies_phone(self, api):
        _, phone = register(api)
        code = sent_codes(phone)[-1]
        response = api.post(
            "/api/v1/auth/phone/verify", {"phone": phone, "code": code}, format="json"
        )
        assert response.status_code == 200
        assert response.json()["phone_verified"] is True

    def test_code_cannot_be_reused(self, api):
        _, phone = register(api)
        code = sent_codes(phone)[-1]
        api.post("/api/v1/auth/phone/verify", {"phone": phone, "code": code}, format="json")
        response = api.post(
            "/api/v1/auth/phone/verify", {"phone": phone, "code": code}, format="json"
        )
        assert response.json()["error"]["code"] == "otp_invalid"

    def test_wrong_codes_lock_after_five_attempts(self, api):
        _, phone = register(api)
        right = sent_codes(phone)[-1]
        wrong = "000000" if right != "000000" else "111111"
        for attempt in range(5):
            response = api.post(
                "/api/v1/auth/phone/verify", {"phone": phone, "code": wrong}, format="json"
            )
            assert response.json()["error"]["details"]["attempts_remaining"] == 4 - attempt
        response = api.post(
            "/api/v1/auth/phone/verify", {"phone": phone, "code": right}, format="json"
        )
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "otp_locked"

    def test_expired_code_is_rejected(self, api):
        _, phone = register(api)
        code = sent_codes(phone)[-1]
        OneTimeCode.objects.filter(phone=phone).update(
            expires_at=timezone.now() - timedelta(seconds=1)
        )
        response = api.post(
            "/api/v1/auth/phone/verify", {"phone": phone, "code": code}, format="json"
        )
        assert response.json()["error"]["code"] == "otp_expired"

    def test_new_code_replaces_old_one(self, api):
        _, phone = register(api)
        first = sent_codes(phone)[-1]
        api.post("/api/v1/auth/phone/request-code", {"phone": phone}, format="json")
        second = sent_codes(phone)[-1]
        if first != second:
            response = api.post(
                "/api/v1/auth/phone/verify", {"phone": phone, "code": first}, format="json"
            )
            assert response.json()["error"]["code"] == "otp_invalid"
        response = api.post(
            "/api/v1/auth/phone/verify", {"phone": phone, "code": second}, format="json"
        )
        assert response.status_code == 200

    def test_code_sending_is_limited_to_three_per_hour(self, api):
        _, phone = register(api)  # first send
        for _ in range(2):
            response = api.post("/api/v1/auth/phone/request-code", {"phone": phone}, format="json")
            assert response.status_code == 202
        response = api.post("/api/v1/auth/phone/request-code", {"phone": phone}, format="json")
        assert response.status_code == 429
        assert len(sent_codes(phone)) == 3

    def test_request_code_for_unknown_phone_looks_the_same(self, api):
        response = api.post(
            "/api/v1/auth/phone/request-code", {"phone": next_phone()}, format="json"
        )
        assert response.status_code == 202


class TestLogin:
    def test_login_and_me(self, api, make_user):
        user = make_user()
        response = api.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": PASSWORD}, format="json"
        )
        assert response.status_code == 200
        assert api.get("/api/v1/auth/me").json()["id"] == str(user.id)

    def test_wrong_password(self, api, make_user):
        user = make_user()
        response = api.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": "nope-nope-1"}, format="json"
        )
        assert response.status_code == 401
        assert response.json()["error"]["code"] == "invalid_credentials"
        assert AuditLog.objects.filter(action="auth.login_failed").count() == 1

    def test_inactive_user_cannot_log_in(self, api, make_user):
        user = make_user(is_active=False)
        response = api.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": PASSWORD}, format="json"
        )
        assert response.json()["error"]["code"] == "invalid_credentials"

    def test_ten_failures_lock_the_account_for_a_while(self, api, make_user):
        user = make_user()
        for _ in range(10):
            api.post(
                "/api/v1/auth/login",
                {"phone": user.phone, "password": "wrong-pass-1"},
                format="json",
            )
        response = api.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": PASSWORD}, format="json"
        )
        assert response.status_code == 429
        assert response.json()["error"]["code"] == "too_many_attempts"

    def test_logout(self, api, make_user):
        login(api, make_user())
        assert api.post("/api/v1/auth/logout").status_code == 204
        assert api.get("/api/v1/auth/me").status_code == 401

    def test_login_requires_csrf_token(self, make_user):
        user = make_user()
        client = APIClient(enforce_csrf_checks=True)
        response = client.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": PASSWORD}, format="json"
        )
        assert response.status_code == 403
        token = client.get("/api/v1/auth/csrf").json()["csrf_token"]
        response = client.post(
            "/api/v1/auth/login",
            {"phone": user.phone, "password": PASSWORD},
            format="json",
            HTTP_X_CSRFTOKEN=token,
        )
        assert response.status_code == 200

    def test_idle_session_expires(self, api, make_user, settings):
        login(api, make_user())
        session = api.session
        session["last_activity"] = timezone.now().timestamp() - (
            settings.SESSION_IDLE_TIMEOUT_SECONDS + 1
        )
        session.save()
        assert api.get("/api/v1/auth/me").status_code == 401


class TestTwoFactor:
    def test_setup_confirm_then_login_requires_code(self, api, make_user):
        import pyotp

        user = make_user()
        login(api, user)
        setup = api.post("/api/v1/auth/2fa/setup").json()
        totp = pyotp.TOTP(setup["secret"])
        response = api.post("/api/v1/auth/2fa/confirm", {"code": totp.now()}, format="json")
        assert response.status_code == 200
        assert response.json()["two_factor_enabled"] is True

        fresh = APIClient()
        response = fresh.post(
            "/api/v1/auth/login", {"phone": user.phone, "password": PASSWORD}, format="json"
        )
        assert response.json()["error"]["code"] == "totp_required"

    def test_login_with_code_marks_session_mfa_verified(self, api, make_user):
        user = make_user()
        totp = enable_totp(user)
        response = api.post(
            "/api/v1/auth/login",
            {"phone": user.phone, "password": PASSWORD, "totp_code": totp.now()},
            format="json",
        )
        assert response.status_code == 200
        assert api.session["mfa_verified"] is True

    def test_a_used_code_cannot_be_replayed(self, make_user):
        user = make_user()
        totp = enable_totp(user)
        code = totp.now()
        first = APIClient().post(
            "/api/v1/auth/login",
            {"phone": user.phone, "password": PASSWORD, "totp_code": code},
            format="json",
        )
        assert first.status_code == 200
        replay = APIClient().post(
            "/api/v1/auth/login",
            {"phone": user.phone, "password": PASSWORD, "totp_code": code},
            format="json",
        )
        assert replay.json()["error"]["code"] == "totp_invalid"

    def test_setup_twice_after_enabling_is_refused(self, api, make_user):
        user = make_user()
        enable_totp(user)
        login(api, user)
        response = api.post("/api/v1/auth/2fa/setup")
        assert response.status_code == 409


class TestPasswordReset:
    def test_reset_with_code(self, api, make_user):
        user = make_user()
        assert (
            api.post(
                "/api/v1/auth/password/reset", {"phone": user.phone}, format="json"
            ).status_code
            == 202
        )
        code = sent_codes(user.phone)[-1]
        response = api.post(
            "/api/v1/auth/password/reset/confirm",
            {"phone": user.phone, "code": code, "new_password": "Another-Strong-77"},
            format="json",
        )
        assert response.status_code == 204
        user.refresh_from_db()
        assert user.check_password("Another-Strong-77")

    def test_unknown_phone_gets_same_answer_and_no_sms(self, api):
        phone = next_phone()
        response = api.post("/api/v1/auth/password/reset", {"phone": phone}, format="json")
        assert response.status_code == 202
        assert sent_codes(phone) == []

    def test_reset_ends_existing_sessions(self, make_user):
        user = make_user()
        other = login(APIClient(), user)
        reset_client = APIClient()
        reset_client.post("/api/v1/auth/password/reset", {"phone": user.phone}, format="json")
        code = sent_codes(user.phone)[-1]
        reset_client.post(
            "/api/v1/auth/password/reset/confirm",
            {"phone": user.phone, "code": code, "new_password": "Another-Strong-77"},
            format="json",
        )
        assert other.get("/api/v1/auth/me").status_code == 401


@pytest.mark.django_db(transaction=True)
def test_two_factor_setups_at_the_same_time_do_not_fail(make_user, monkeypatch):
    """Found in the local preview: the 2FA page started set-up twice and the second failed."""
    import threading

    import pyotp
    from django.db import connection

    from apps.accounts import services
    from apps.accounts.models import TotpDevice

    user = make_user(platform_role=User.PlatformRole.SUPER_ADMIN)
    barrier = threading.Barrier(2, timeout=10)
    real_secret = pyotp.random_base32

    def secret_after_both_arrive():
        barrier.wait()  # both requests reach the database step together
        return real_secret()

    monkeypatch.setattr(pyotp, "random_base32", secret_after_both_arrive)
    results, errors = [], []

    def start():
        try:
            results.append(services.start_totp_setup(User.objects.get(pk=user.pk)))
        except Exception as exc:  # noqa: BLE001 - the test reports any failure
            errors.append(exc)
        finally:
            connection.close()

    threads = [threading.Thread(target=start) for _ in range(2)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()

    assert errors == []
    assert len(results) == 2
    assert TotpDevice.objects.filter(user=user, confirmed_at__isnull=True).count() == 1


def test_setup_after_a_confirmation_that_raced_the_check_is_refused(make_user, monkeypatch):
    """The enabled-check runs before the lock; a device confirmed in between must still block."""
    from unittest.mock import PropertyMock, patch

    from apps.accounts import services
    from apps.accounts.models import TotpDevice

    user = make_user(platform_role=User.PlatformRole.SUPER_ADMIN)
    # The earlier check sees "not enabled" but a confirmed device already exists.
    confirmed = TotpDevice.objects.create(user=user, secret_enc="enc", confirmed_at=timezone.now())
    with patch.object(User, "two_factor_enabled", new_callable=PropertyMock, return_value=False):
        with pytest.raises(services.ServiceError) as exc:
            services.start_totp_setup(user)
    assert exc.value.status_code == 409
    assert exc.value.code == "totp_already_enabled"
    # The confirmed device is untouched, and no unconfirmed one was added.
    assert TotpDevice.objects.get(user=user).pk == confirmed.pk
