# SmartHotspot dashboard

The owner and platform-admin dashboards (SDD 9.2, 9.3, decision D-10): React 19,
TypeScript, React Router and TanStack Query, built to static files that Nginx serves
from the same domain as the API.

```sh
npm install
npm run dev        # http://localhost:5173, proxies /api to Django on :8000
npm run build      # dist/ → /srv/smarthotspot/dashboard on server 1
```

With `python manage.py seed_demo` in the backend, sign in as the demo owner
(+255700000001 / Demo-Owner-2026) or cashier (+255700000002 / Demo-Cashier-2026).
The demo super admin (+255700000000 / Demo-Admin-2026) must set up two-factor
sign-in on first login.

| Folder | Holds |
| --- | --- |
| `src/lib/` | API client (CSRF, error shape), types, formats, English/Kiswahili text, session and roles |
| `src/components/` | Shell (menu, business switcher, theme and language), tables, dialogs, states |
| `src/pages/owner/` | Overview, vouchers, payments and refunds, sessions, customers, reports, locations, routers, packages, merchant account, staff, subscription, settings |
| `src/pages/admin/` | Business approval, transactions, reconciliation, plans, audit log, platform totals |

Screens follow the role rules in SDD 10.2: a cashier sees vouchers and their own sales;
money settings, staff and customer data export are for owners only. The API enforces
the same rules; the menu only hides what a role cannot use.
