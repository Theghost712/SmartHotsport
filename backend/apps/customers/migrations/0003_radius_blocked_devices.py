"""FreeRADIUS refuses blocked phones as well as locked-out ones (FR-099, FR-145).

radius_device_locked() is what the FreeRADIUS sites call before every login, on both
servers; on server 2 it reads the replica, so blocks hold while server 1 is down.
"""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION radius_device_locked(mac text, nas inet) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    -- $1 = the phone's MAC (Calling-Station-Id), $2 = the router's tunnel address.
    -- Positional, because blocked_devices has a column called mac.
    SELECT EXISTS (
        SELECT 1 FROM blocked_devices b
        JOIN network_devices d ON d.business_id = b.business_id
        WHERE (d.tunnel_ip = $2 OR d.tunnel_ip_secondary = $2)
          AND b.mac = upper(replace($1, '-', ':'))
    ) OR (
        SELECT count(*) >= 5
        FROM radpostauth
        WHERE nasipaddress = $2 AND callingstationid = $1 AND reply = 'Access-Reject'
          AND authdate > now() - interval '15 minutes'
    )
$$;
"""

BACKWARD = """
CREATE OR REPLACE FUNCTION radius_device_locked(mac text, nas inet) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT count(*) >= 5
    FROM radpostauth
    WHERE nasipaddress = nas AND callingstationid = mac AND reply = 'Access-Reject'
      AND authdate > now() - interval '15 minutes'
$$;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("customers", "0002_blockeddevice"),
        ("radius", "0001_radius_schema"),
        ("devices", "0003_host_index_sequence"),
    ]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
