import pytest
from django.core.management import call_command

pytestmark = pytest.mark.django_db


def test_metrics_need_the_token(client):
    assert client.get("/metrics").status_code == 404
    assert client.get("/metrics", HTTP_AUTHORIZATION="Bearer wrong").status_code == 404


def test_metrics_expose_the_alert_signals(client, hotspot):
    response = client.get("/metrics", HTTP_AUTHORIZATION="Bearer dev-metrics-token")
    assert response.status_code == 200
    text = response.content.decode()
    for name in (
        "smarthotspot_payment_pending_oldest_seconds 0",
        "smarthotspot_outbox_backlog",
        'smarthotspot_devices{status="online"} 1',
        'smarthotspot_radius_auth_1h{reply="Access-Reject"} 0',
        "smarthotspot_radacct_default_rows 0",
        "smarthotspot_replica_lag_seconds",
        "smarthotspot_celery_queue_length",
    ):
        assert name in text, name


def test_seed_demo_runs_twice(capsys):
    call_command("seed_demo")
    call_command("seed_demo")
    out = capsys.readouterr().out
    assert "Demo data already present." in out
    from apps.payments.models import Payment

    assert Payment.all_objects.filter(status="successful").count() == 6
