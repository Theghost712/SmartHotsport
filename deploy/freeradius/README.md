# FreeRADIUS configuration

FreeRADIUS 3.2 on both servers (SDD 3.1, 6). Files here are templates; secrets come
from the service environment, never from these files.

| File | Install as |
| --- | --- |
| `mods-available/smarthotspot_sql` | `/etc/freeradius/3.0/mods-enabled/sql` |
| `sites-available/smarthotspot` | `/etc/freeradius/3.0/sites-enabled/smarthotspot` |
| `sites-available/smarthotspot-dynamic-clients` | `/etc/freeradius/3.0/sites-enabled/smarthotspot-dynamic-clients` |

Remove `sites-enabled/default` and `sites-enabled/inner-tunnel`, and empty
`clients.conf`: routers are known only through their tunnel addresses.

## Environment

Set in `/etc/systemd/system/freeradius.service.d/env.conf` (readable by root only):

```
[Service]
Environment=RADIUS_DB_HOST=127.0.0.1
Environment=RADIUS_DB_PORT=5432
Environment=RADIUS_DB_NAME=smarthotspot
Environment=RADIUS_DB_USER=smarthotspot_radius
Environment=RADIUS_DB_PASSWORD=...
Environment=RADIUS_SECRET_KEY=...   # same value as the Django setting; letters and digits
```

On server 2, `RADIUS_DB_HOST` points at the local read-only replica for logins.
Accounting on server 2 must reach the primary: point a second `sql` instance at the
primary over the server link, and buffer through a `detail` file so nothing is lost
while the primary is unreachable (SDD 3.1). Do not repeat the `NAS-IP-Address` update
in the replay server.

## Checking it

`backend/tests/test_freeradius_integration.py` starts FreeRADIUS with these files and
checks a CHAP login, the reply limits, accounting, the device limit and the lockout.
CI runs it in the `radius` job.
