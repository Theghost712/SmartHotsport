"""Load test for the portal and the owner dashboard API (SRS 4.1, 4.5).

    pip install locust
    SH_LOCATION=<location uuid> SH_PACKAGE=<package uuid> SH_PHONE=+255700000001 \
    SH_PASSWORD=Demo-Owner-2026 SH_BUSINESS=<business uuid> \
        locust -f loadtest/locustfile.py --host https://staging.smarthotspot.co.tz

Run against staging with the fake payment provider, never against production.
`python manage.py seed_demo` creates the IDs and logins used here.
"""

import os
import random

from locust import HttpUser, between, task

LOCATION = os.environ.get("SH_LOCATION", "")
PACKAGE = os.environ.get("SH_PACKAGE", "")
BUSINESS = os.environ.get("SH_BUSINESS", "")


class PortalVisitor(HttpUser):
    """A phone on the hotspot: opens the portal, checks a code, sometimes starts a payment."""

    weight = 8
    wait_time = between(2, 8)

    def on_start(self):
        self.mac = ":".join(f"{random.randint(0, 255):02X}" for _ in range(6))  # noqa: S311

    @task(5)
    def portal_page(self):
        self.client.get(f"/p/{LOCATION}/?mac={self.mac}&ip=10.5.50.2", name="/p/[location]/")

    @task(3)
    def check_code(self):
        self.client.post(
            "/p/api/vouchers/check",
            json={"location_id": LOCATION, "code": "ABCDEFGHJK", "mac": self.mac},
            name="/p/api/vouchers/check",
        )

    @task(1)
    def start_payment(self):
        number = f"+2557{random.randint(10_000_000, 99_999_999)}"  # noqa: S311
        response = self.client.post(
            "/p/api/payments",
            json={
                "location_id": LOCATION,
                "package_id": PACKAGE,
                "msisdn": number,
                "mac": self.mac,
                "consent": True,
            },
            name="/p/api/payments",
        )
        if response.status_code == 201:
            body = response.json()
            self.client.get(
                f"/p/api/payments/{body['reference']}?token={body['token']}",
                name="/p/api/payments/[reference]",
            )


class Owner(HttpUser):
    """An owner with the dashboard open."""

    weight = 1
    wait_time = between(5, 15)

    def on_start(self):
        token = self.client.get("/api/v1/auth/csrf").json()["csrf_token"]
        self.client.headers["X-CSRFToken"] = token
        self.client.post(
            "/api/v1/auth/login",
            json={"phone": os.environ["SH_PHONE"], "password": os.environ["SH_PASSWORD"]},
        )
        self.base = f"/api/v1/businesses/{BUSINESS}"

    @task(3)
    def overview(self):
        self.client.get(f"{self.base}/overview", name="/overview")

    @task(2)
    def sessions(self):
        self.client.get(f"{self.base}/sessions/active", name="/sessions/active")

    @task(1)
    def sales_report(self):
        self.client.get(f"{self.base}/reports/sales?group_by=day", name="/reports/sales")
