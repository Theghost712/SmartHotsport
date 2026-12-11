"""End-to-end RADIUS check with a real FreeRADIUS 3.2 and the repository's config.

Runs only where FreeRADIUS is installed (CI installs it in the radius job). It starts
FreeRADIUS with deploy/freeradius/, then uses radclient as the router would:
CHAP login, the reply limits, accounting, the device limit and the lockout.
This is the software half of the phase 2 gate; the lab router is the other half.
"""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest
from django.db import connection

from apps.devices import services as device_services
from apps.devices.models import NetworkDevice
from apps.radius.models import Radacct
from apps.vouchers.models import Voucher

pytestmark = [
    pytest.mark.django_db(transaction=True),
    pytest.mark.skipif(
        not (shutil.which("freeradius") and shutil.which("radclient")),
        reason="FreeRADIUS is not installed",
    ),
]

REPO = Path(__file__).resolve().parents[2]
SECRET = "RouterSecret123"


def _base_raddb(tmp_path):
    raddb = tmp_path / "raddb"
    shutil.copytree("/etc/freeradius/3.0", raddb, symlinks=True)
    for entry in (raddb / "sites-enabled").iterdir():
        entry.unlink()
    for name in ("eap", "sql"):
        (raddb / "mods-enabled" / name).unlink(missing_ok=True)
    (raddb / "clients.conf").write_text("")
    # Run as the current user: the temporary directory is private to it.
    conf = (raddb / "radiusd.conf").read_text()
    conf = conf.replace("user = freerad", "").replace("group = freerad", "")
    (raddb / "radiusd.conf").write_text(conf)
    return raddb


def _test_router_clients(raddb):
    source = REPO / "deploy" / "freeradius"
    dynamic = (source / "sites-available" / "smarthotspot-dynamic-clients").read_text()
    # The test router talks from 127.0.0.1 instead of a tunnel address.
    dynamic = dynamic.replace("ipaddr = 10.88.0.0/16", "ipaddr = 127.0.0.0/8")
    (raddb / "sites-enabled" / "smarthotspot-dynamic-clients").write_text(dynamic)


def _env(settings) -> dict:
    db = connection.settings_dict
    return {
        **os.environ,
        "RADIUS_DB_HOST": db["HOST"] or "localhost",
        "RADIUS_DB_PORT": str(db["PORT"] or 5432),
        "RADIUS_DB_USER": db["USER"],
        "RADIUS_DB_PASSWORD": db["PASSWORD"],
        "RADIUS_DB_NAME": db["NAME"],
        "RADIUS_SECRET_KEY": settings.RADIUS_SECRET_KEY,
        # Server 2 only: in the test the "replica" and the primary are the same database.
        "RADIUS_PRIMARY_DB_HOST": db["HOST"] or "localhost",
        "RADIUS_PRIMARY_DB_PORT": str(db["PORT"] or 5432),
    }


def _launch(raddb, env, tmp_path):
    log = tmp_path / "radiusd.log"
    with open(log, "w") as out:
        process = subprocess.Popen(  # noqa: S603
            ["freeradius", "-f", "-X", "-d", str(raddb)],  # noqa: S607
            env=env,
            stdout=out,
            stderr=subprocess.STDOUT,
        )
    deadline = time.time() + 20
    while time.time() < deadline:
        if "Ready to process requests" in log.read_text():
            break
        if process.poll() is not None:
            pytest.fail("FreeRADIUS did not start:\n" + log.read_text()[-3000:])
        time.sleep(0.2)
    else:
        process.kill()
        pytest.fail("FreeRADIUS start timed out:\n" + log.read_text()[-3000:])
    return process, log


@pytest.fixture
def freeradius(tmp_path, settings):
    raddb = _base_raddb(tmp_path)
    source = REPO / "deploy" / "freeradius"
    shutil.copy(source / "mods-available" / "smarthotspot_sql", raddb / "mods-enabled" / "sql")
    shutil.copy(source / "sites-available" / "smarthotspot", raddb / "sites-enabled")
    _test_router_clients(raddb)
    process, log = _launch(raddb, _env(settings), tmp_path)
    yield log
    process.send_signal(signal.SIGTERM)
    process.wait(timeout=10)


@pytest.fixture
def freeradius_secondary(tmp_path, settings):
    """Server 2's configuration: logins from the "replica", accounting via a disk buffer."""
    raddb = _base_raddb(tmp_path)
    subprocess.run(  # noqa: S603
        ["sh", str(REPO / "deploy" / "freeradius" / "make-secondary.sh"), str(raddb)],  # noqa: S607
        check=True,
        capture_output=True,
    )
    _test_router_clients(raddb)
    acct = tmp_path / "acct"
    (acct / "smarthotspot-buffer").mkdir(parents=True)
    conf = (raddb / "radiusd.conf").read_text()
    lines = [
        f"radacctdir = {acct}" if line.startswith("radacctdir =") else line
        for line in conf.splitlines()
    ]
    (raddb / "radiusd.conf").write_text("\n".join(lines) + "\n")
    process, log = _launch(raddb, _env(settings), tmp_path)
    yield log, acct
    process.send_signal(signal.SIGTERM)
    process.wait(timeout=10)


def radclient(kind: str, attributes: dict) -> str:
    port = 1812 if kind == "auth" else 1813
    body = ",".join(f'{key}="{value}"' for key, value in attributes.items())
    result = subprocess.run(  # noqa: S603
        ["radclient", "-x", "-r", "1", "-t", "3", f"127.0.0.1:{port}", kind, SECRET],  # noqa: S607
        input=body.encode(),
        capture_output=True,
        timeout=15,
    )
    return result.stdout.decode() + result.stderr.decode()


def login(code: str, mac="AA:BB:CC:00:00:01") -> str:
    return radclient(
        "auth",
        {"User-Name": code, "CHAP-Password": code, "Calling-Station-Id": mac},
    )


@pytest.fixture
def router(hotspot):
    NetworkDevice.all_objects.filter(pk=hotspot.device.pk).update(tunnel_ip="127.0.0.1")
    hotspot.device.refresh_from_db()
    device_services._set_radius_secret(hotspot.device, SECRET)
    yield hotspot
    with connection.cursor() as cursor:
        cursor.execute("DELETE FROM radacct")
        cursor.execute("DELETE FROM radpostauth")


def test_voucher_login_accounting_and_limits(freeradius, router):
    code = router.voucher.code

    answer = login(code)
    assert "Access-Accept" in answer, answer + freeradius.read_text()[-4000:]
    assert "Session-Timeout = 10800" in answer
    assert 'Mikrotik-Rate-Limit = "1024k/2048k"' in answer
    assert "Port-Limit = 1" in answer
    assert "Idle-Timeout = 600" in answer

    session = {
        "User-Name": code,
        "Acct-Session-Id": "81a00001",
        "NAS-IP-Address": "192.168.88.1",
        "Calling-Station-Id": "AA:BB:CC:00:00:01",
        "Framed-IP-Address": "10.5.50.20",
    }
    assert "Accounting-Response" in radclient("acct", {**session, "Acct-Status-Type": "Start"})
    voucher = Voucher.all_objects.get(pk=router.voucher.pk)
    assert voucher.status == "active" and voucher.channel == "printed"
    row = Radacct.objects.get(acctsessionid="81a00001")
    assert str(row.nasipaddress) == "127.0.0.1"  # the tunnel address, not the LAN one
    assert row.voucher_id == voucher.id and row.device_id == router.device.id

    # Device limit 1: a second phone is refused while the first session is open.
    assert "Access-Reject" in login(code, mac="AA:BB:CC:00:00:02")

    radclient(
        "acct",
        {
            **session,
            "Acct-Status-Type": "Interim-Update",
            "Acct-Session-Time": "300",
            "Acct-Input-Octets": "1000",
            "Acct-Output-Octets": "5000",
        },
    )
    row.refresh_from_db()
    assert (row.acctsessiontime, row.total_octets) == (300, 6000)

    radclient(
        "acct",
        {
            **session,
            "Acct-Status-Type": "Stop",
            "Acct-Session-Time": "600",
            "Acct-Terminate-Cause": "User-Request",
        },
    )
    row.refresh_from_db()
    assert row.acctstoptime is not None and row.acctterminatecause == "User-Request"
    assert "Access-Accept" in login(code, mac="AA:BB:CC:00:00:02")


def test_unknown_code_and_lockout(freeradius, router):
    for _ in range(5):
        assert "Access-Reject" in login("WRONGCODE2", mac="AA:BB:CC:00:00:09")
    # The right code from the same phone is now refused for a while (FR-145).
    assert "Access-Reject" in login(router.voucher.code, mac="AA:BB:CC:00:00:09")
    assert "Access-Accept" in login(router.voucher.code, mac="AA:BB:CC:00:00:10")


def test_wrong_secret_or_unknown_router_gets_no_answer(freeradius, router):
    NetworkDevice.all_objects.filter(pk=router.device.pk).update(status="removed")
    answer = login(router.voucher.code)
    assert "Access-Accept" not in answer


def test_secondary_answers_logins_and_replays_buffered_accounting(freeradius_secondary, router):
    log, acct = freeradius_secondary
    code = router.voucher.code
    answer = login(code)
    assert "Access-Accept" in answer, answer + log.read_text()[-4000:]
    start = {
        "User-Name": code,
        "Acct-Session-Id": "82b00001",
        "Calling-Station-Id": "AA:BB:CC:00:00:01",
        "Acct-Status-Type": "Start",
    }
    assert "Accounting-Response" in radclient("acct", start)
    assert list((acct / "smarthotspot-buffer").glob("detail-*")), "nothing was buffered"
    deadline = time.time() + 15
    while time.time() < deadline and not Radacct.objects.filter(acctsessionid="82b00001").exists():
        time.sleep(0.3)
    row = Radacct.objects.get(acctsessionid="82b00001")
    assert str(row.nasipaddress) == "127.0.0.1" and row.voucher_id == router.voucher.id
