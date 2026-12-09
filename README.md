# SmartHotspot

SmartHotspot is a multi-tenant platform that lets Wi-Fi hotspot businesses in Tanzania
sell internet access by voucher and mobile money, and manage their MikroTik routers
from one dashboard.

## Status

| Phase | Scope | State |
| --- | --- | --- |
| 1. Foundation | Accounts, two-factor, businesses and members, tenant isolation, audit log, outbox, CI | Built |
| 2. MikroTik and RADIUS | WireGuard, device registration, FreeRADIUS, locations, packages | Built; lab router check pending |
| 3. Vouchers and sessions | Voucher generation and printing, portal voucher login, limits | Built; lab router check pending |
| 4. Online payments | Provider interface, callbacks, refunds, ledger, reconciliation, customers | Built; AzamPay adapter added (docs/adr/0002), sandbox run pending |
| 5. Reporting, hardening, pilot | Reports, subscriptions, retention, monitoring, second server, security and load tests | Built; pilot not started |

Requirements and design live in the SmartHotspot SRS v1.1 and Software Design
Document v1.0; section numbers in code comments (for example "SDD 10.3") refer to
those documents.

## Repository layout

```
backend/            Django project (API, captive portal, background jobs)
  config/           settings and URLs
  apps/core/        shared pieces: errors, logging, encryption, phone numbers, rate limits
  apps/accounts/    users, one-time codes, login, two-factor
  apps/tenancy/     businesses, members, per-request business access
  apps/audit/       append-only audit log
  apps/notifications/  outbox for SMS and email
  apps/locations/   hotspot sites
  apps/catalog/     packages and where they are offered
  apps/vouchers/    voucher codes, batches, status rules (database trigger)
  apps/devices/     routers, tunnel addresses, set-up scripts, health checks, drivers
                    (MikroTik; TP-Link Omada controllers, docs/adr/0003)
  apps/radius/      RADIUS schema and views, sessions, usage roll-up, Disconnect
  apps/portal/      captive portal pages (Kiswahili first) and the router login page
  apps/customers/   buyers' numbers, consent, block, export and deletion
  apps/payments/    merchant accounts, purchases, callbacks, refunds, activation, reconciliation
  apps/ledger/      double-entry ledger with database-checked balance
  apps/reporting/   sales, payments and usage reports (JSON, CSV, PDF) and the overview
  apps/subscriptions/  plans, paid-up dates, 7-day grace period
  apps/retention/   automatic retention periods (SRS 4.7)
  apps/monitoring/  /metrics for Prometheus (SDD 11.3)
  tests/            cross-module tests (tenant isolation, FreeRADIUS end to end)
deploy/freeradius/  FreeRADIUS 3.2 module and virtual servers
deploy/postgres/    database roles
docs/adr/           design decisions made during the build (0002: AzamPay, 0003: Omada/Ruijie)
.github/workflows/  CI
deploy/             Compose (server 1), Nginx, FreeRADIUS (both servers), PostgreSQL, Prometheus, WAL-G backups
loadtest/           Locust and RADIUS load scripts
docker-compose.yml  local PostgreSQL and Redis
```

## Local development

Requirements: Python 3.12+, Docker (or a local PostgreSQL 16 and Redis).

```sh
docker compose up -d                      # PostgreSQL and Redis
cd backend
python -m venv .venv && . .venv/bin/activate
pip install -r requirements-dev.txt
cp .env.example .env                      # then load it, e.g. with direnv or `set -a; . ./.env`
python manage.py migrate
python manage.py create_super_admin --phone 0754000000 --full-name "Your Name"
python manage.py runserver
celery -A config worker -B -l info     # background jobs (needs Redis)
```

- API documentation: http://localhost:8000/api/docs/
- Captive portal for a location: http://localhost:8000/p/<location-id>/
- Health check: http://localhost:8000/healthz
- In development, SMS messages (including one-time codes) are written to the log.
- `python manage.py seed_demo` creates a demo business, packages, a router and sales.
- `python manage.py fake_payment <reference> approve` completes a portal payment made
  with the fake provider.
- AzamPay: add `azampay=apps.payments.providers.azampay.AzamPayProvider` to
  `PAYMENT_PROVIDERS` and set the `AZAMPAY_*` settings (see `.env.example` and
  docs/adr/0002). Each business enters its AzamPay app details on the merchant
  account page and registers the callback URL shown there in the AzamPay portal
  (`python manage.py azampay_callback_url <business id>` prints it too).

## Checks

```sh
cd backend
ruff check . && ruff format --check .
python manage.py makemigrations --check --dry-run
python -m pytest
```

CI runs the same checks on every pull request, including the tenant isolation suite
in `backend/tests/test_tenant_isolation.py`, which calls every business endpoint as a
member of another business and expects 404.

## Conventions

- Business logic lives in each app's `services.py`; views stay thin.
- Tenant-owned models inherit `TenantScopedModel`: `Model.objects` refuses queries
  without `.for_business(...)`. `Model.all_objects` is for deliberate cross-tenant code.
- Every error response has the shape `{"error": {"code", "message", "details"}}`.
- Money is stored as whole TZS integers; times are stored in UTC.
