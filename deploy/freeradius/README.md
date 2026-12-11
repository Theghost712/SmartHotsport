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

## Server 2

Run `sh make-secondary.sh /etc/freeradius/3.0` on server 2 instead of copying the files
above. It installs:

| File | Role |
| --- | --- |
| `mods-enabled/sql` | Logins from the **local read-only replica** (`RADIUS_DB_*`) |
| `mods-enabled/sql_primary` | Same queries against the **primary** (`RADIUS_PRIMARY_DB_HOST`, `RADIUS_PRIMARY_DB_PORT`) |
| `mods-enabled/smarthotspot_buffer` | Writes accounting to `${radacctdir}/smarthotspot-buffer/` |
| `sites-enabled/smarthotspot` (from `smarthotspot-secondary`) | Logins; accounting into the buffer; login log to the primary when reachable |
| `sites-enabled/smarthotspot-accounting-replay` | Reads the buffer and writes it to the primary, retrying every 30 s |

Add `RADIUS_PRIMARY_DB_HOST` and `RADIUS_PRIMARY_DB_PORT` to the service environment.
The NAS address is set once, when the request is buffered, and not again on replay.
While server 1 is down, the wrong-code lockout counts only what the replica has.

## Checking it

`backend/tests/test_freeradius_integration.py` starts FreeRADIUS with these files and
checks a CHAP login, the reply limits, accounting, the device limit and the lockout,
and that server 2's configuration answers logins and replays buffered accounting.
CI runs it in the `radius` job.
