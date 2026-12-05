import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

from apps.portal.strings import STRINGS, duration
from apps.vouchers.models import Voucher

pytestmark = pytest.mark.django_db

CHECK = "/p/api/vouchers/check"


def post_check(client, spot, code, mac="AA:BB:CC:DD:EE:FF"):
    return client.post(
        CHECK,
        json.dumps({"location_id": str(spot.location.id), "code": code, "mac": mac}),
        content_type="application/json",
    )


def test_every_message_exists_in_both_languages():
    assert set(STRINGS["sw"]) == set(STRINGS["en"])
    assert all(STRINGS["sw"].values()) and all(STRINGS["en"].values())


@pytest.mark.parametrize(
    ("seconds", "english", "swahili"),
    [
        (60, "1 minute", "Dakika 1"),
        (1800, "30 minutes", "Dakika 30"),
        (3600, "1 hour", "Saa 1"),
        (5400, "1.5 hours", "Saa 1.5"),
        (3 * 3600, "3 hours", "Saa 3"),
        (86400, "1 day", "Siku 1"),
        (7 * 86400, "7 days", "Siku 7"),
    ],
)
def test_durations_read_naturally(seconds, english, swahili):
    assert duration(seconds, "en") == english
    assert duration(seconds, "sw") == swahili


def test_page_opens_in_swahili_with_packages(client, hotspot):
    response = client.get(
        f"/p/{hotspot.location.id}/?mac=AA:BB&login=http://10.5.50.1/login&cid=0a&cch=00ff"
    )
    html = response.content.decode()
    assert response.status_code == 200
    assert 'lang="sw"' in html and "Chagua kifurushi" in html
    assert "Standard" in html and "TSh 1,000" in html
    assert "Nunua vocha kwa muhudumu" in html  # online selling not enabled yet
    assert "script-src 'nonce-" in response["Content-Security-Policy"]
    assert len(response.content) < 300 * 1024  # NFR-037
    assert '"login": "http://10.5.50.1/login"' in html


def test_english_and_unsafe_parameters(client, hotspot):
    response = client.get(f"/p/{hotspot.location.id}/?lang=en&login=javascript:alert(1)&cid=zz")
    html = response.content.decode()
    assert "Choose a package" in html
    assert "javascript:alert" not in html.split('id="portal-data"')[1]


def test_valid_voucher_is_accepted(client, hotspot):
    code = hotspot.voucher.code
    response = post_check(client, hotspot, f"{code[:5].lower()} {code[5:]}")
    assert response.json()["valid"] is True
    assert response.json()["seconds_left"] == 3 * 3600


@pytest.mark.parametrize(
    "status,reason",
    [
        ("suspended", "suspended"),
        ("used", "used"),
        ("expired", "expired"),
        ("refunded", "refunded"),
    ],
)
def test_refused_vouchers_say_why(client, hotspot, status, reason):
    path = {
        "suspended": ["suspended"],
        "used": ["active", "used"],
        "expired": ["expired"],
        "refunded": ["sold", "refunded"],
    }[status]
    for step in path:
        Voucher.all_objects.filter(pk=hotspot.voucher.pk).update(status=step)
    response = post_check(client, hotspot, hotspot.voucher.code)
    assert response.json() == {"valid": False, "reason": reason}


def test_not_offered_here(client, hotspot, make_location):
    other = make_location(hotspot.business, name="Other site")
    response = client.post(
        CHECK,
        json.dumps({"location_id": str(other.id), "code": hotspot.voucher.code}),
        content_type="application/json",
    )
    assert response.json()["reason"] == "not_offered_here"


def test_voucher_of_another_business_is_unknown(
    client, hotspot, make_business, make_package, make_voucher
):
    other = make_business()
    foreign = make_voucher(other, make_package(other))
    assert post_check(client, hotspot, foreign.code).json()["reason"] == "unknown"


def test_five_failures_lock_the_phone(client, hotspot):
    for _ in range(5):
        assert post_check(client, hotspot, "WRONGCODE2").json()["reason"] == "unknown"
    locked = post_check(client, hotspot, hotspot.voucher.code)
    assert locked.status_code == 429 and locked.json()["reason"] == "locked"
    other_phone = post_check(client, hotspot, hotspot.voucher.code, mac="11:22:33:44:55:66")
    assert other_phone.json()["valid"] is True


def test_balance_check(client, hotspot):
    url = f"/p/api/vouchers/{hotspot.voucher.code}/remaining?location_id={hotspot.location.id}"
    body = client.get(url + "&lang=en").json()
    assert body["time_left"] == "3 hours" and body["data_left"] == "Unlimited"
    assert client.get(url.replace(hotspot.voucher.code, "NOPE2345")).status_code == 404


def test_router_login_page_keeps_routeros_variables(client, hotspot):
    html = client.get(f"/p/{hotspot.location.id}/router-login.html").content.decode()
    for variable in ("$(mac)", "$(ip)", "$(link-login-only)", "$(chap-id)", "$(chap-challenge)"):
        assert variable in html
    assert f"/p/{hotspot.location.id}/" in html and "/p/ping" in html


def test_ping_and_unknown_location(client):
    response = client.get("/p/ping")
    assert response.status_code == 200 and response["Content-Type"] == "image/gif"
    assert client.get("/p/not-a-uuid/").status_code == 404
    assert client.post(CHECK, "{}", content_type="application/json").status_code == 404


@pytest.mark.skipif(not shutil.which("node"), reason="Node.js is not installed")
def test_browser_chap_matches_routeros():
    import hashlib

    script = Path(__file__).resolve().parents[1] / "templates" / "portal" / "_md5.js"
    cases = []
    for length in (0, 1, 10, 55, 56, 64, 100):
        cases.append([os.urandom(1).hex(), "A" * length, os.urandom(16).hex()])
    program = (
        f"eval(require('fs').readFileSync({json.dumps(str(script))}, 'utf8'));"
        f"console.log(JSON.stringify({json.dumps(cases)}.map(c => chapResponse(c[0], c[1], c[2]))))"
    )
    output = subprocess.run(  # noqa: S603
        ["node", "-e", program],  # noqa: S607
        capture_output=True,
        check=True,
    ).stdout
    expected = [
        hashlib.md5(bytes.fromhex(c) + p.encode() + bytes.fromhex(h)).hexdigest()  # noqa: S324
        for c, p, h in cases
    ]
    assert json.loads(output) == expected
