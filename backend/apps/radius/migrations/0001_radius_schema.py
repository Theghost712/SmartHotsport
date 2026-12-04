"""RADIUS tables, views and triggers (SDD 6.1 to 6.3, D-03).

FreeRADIUS reads two views over the vouchers, ``radius_check`` and ``radius_reply``,
filtered by the voucher code and the router's tunnel address, and writes accounting
to ``radacct``, which is partitioned by month (NFR-050). Router RADIUS secrets are
read through ``radius_client_secret`` with a key FreeRADIUS holds (docs/adr/0001).
"""

from django.db import migrations

FORWARD = r"""
CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- Accounting --------------------------------------------------------------------
CREATE TABLE radacct (
    radacctid           bigserial,
    acctsessionid       text NOT NULL,
    acctuniqueid        text NOT NULL,
    username            text,
    realm               text,
    nasipaddress        inet NOT NULL,
    nasportid           text,
    nasporttype         text,
    acctstarttime       timestamptz NOT NULL,
    acctupdatetime      timestamptz,
    acctstoptime        timestamptz,
    acctinterval        bigint,
    acctsessiontime     bigint,
    acctauthentic       text,
    connectinfo_start   text,
    connectinfo_stop    text,
    acctinputoctets     bigint,
    acctoutputoctets    bigint,
    calledstationid     text,
    callingstationid    text,
    acctterminatecause  text,
    servicetype         text,
    framedprotocol      text,
    framedipaddress     inet,
    framedipv6address   inet,
    framedipv6prefix    inet,
    framedinterfaceid   text,
    delegatedipv6prefix inet,
    class               text,
    business_id         uuid,
    device_id           uuid,
    voucher_id          uuid,
    PRIMARY KEY (radacctid, acctstarttime),
    UNIQUE (acctuniqueid, acctstarttime)
) PARTITION BY RANGE (acctstarttime);

CREATE INDEX radacct_uniqueid_open ON radacct (acctuniqueid) WHERE acctstoptime IS NULL;
CREATE INDEX radacct_voucher ON radacct (voucher_id, acctstarttime);
CREATE INDEX radacct_business_start ON radacct (business_id, acctstarttime);
CREATE INDEX radacct_username_open ON radacct (username) WHERE acctstoptime IS NULL;
CREATE INDEX radacct_nas_open ON radacct (nasipaddress) WHERE acctstoptime IS NULL;
CREATE INDEX radacct_update_open ON radacct (acctupdatetime) WHERE acctstoptime IS NULL;

-- Catches rows outside every monthly partition; it should stay empty (an alert
-- fires if not). Monthly partitions are created ahead by radacct_ensure_partitions.
CREATE TABLE radacct_default PARTITION OF radacct DEFAULT;

CREATE OR REPLACE FUNCTION radacct_ensure_partitions(months_ahead int DEFAULT 2)
RETURNS SETOF text LANGUAGE plpgsql AS $$
DECLARE
    first_month date := date_trunc('month', now() AT TIME ZONE 'UTC')::date;
    month_start date;
    part_name text;
BEGIN
    FOR i IN -1..months_ahead LOOP
        month_start := (first_month + make_interval(months => i))::date;
        part_name := 'radacct_' || to_char(month_start, 'YYYY_MM');
        IF to_regclass(part_name) IS NULL THEN
            EXECUTE format(
                'CREATE TABLE %I PARTITION OF radacct FOR VALUES FROM (%L) TO (%L)',
                part_name,
                (month_start::timestamp AT TIME ZONE 'UTC'),
                ((month_start + interval '1 month')::timestamp AT TIME ZONE 'UTC')
            );
            RETURN NEXT part_name;
        END IF;
    END LOOP;
END
$$;

SELECT radacct_ensure_partitions(2);

-- Login attempts, for the per-device lockout (FR-145). Passwords are never stored.
CREATE TABLE radpostauth (
    id               bigserial PRIMARY KEY,
    username         text NOT NULL,
    reply            text NOT NULL,
    calledstationid  text,
    callingstationid text,
    nasipaddress     inet,
    authdate         timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX radpostauth_lockout
    ON radpostauth (nasipaddress, callingstationid, authdate)
    WHERE reply = 'Access-Reject';
CREATE INDEX radpostauth_authdate ON radpostauth (authdate);

-- Remaining usage -------------------------------------------------------------------
CREATE OR REPLACE FUNCTION voucher_seconds_left(v vouchers, at_time timestamptz DEFAULT now())
RETURNS bigint LANGUAGE sql STABLE AS $$
    SELECT GREATEST(0, LEAST(
        CASE WHEN v.expires_at IS NULL THEN (v.terms->>'validity_seconds')::bigint
             ELSE floor(extract(epoch FROM (v.expires_at - at_time)))::bigint END,
        CASE WHEN v.terms->>'usage_seconds' IS NULL THEN NULL
             WHEN v.terms->>'time_counting' = 'elapsed' AND v.first_login_at IS NOT NULL
                 THEN (v.terms->>'usage_seconds')::bigint
                      - floor(extract(epoch FROM (at_time - v.first_login_at)))::bigint
             WHEN v.terms->>'time_counting' = 'elapsed'
                 THEN (v.terms->>'usage_seconds')::bigint
             ELSE (v.terms->>'usage_seconds')::bigint - v.used_seconds END
    ))
$$;

CREATE OR REPLACE FUNCTION voucher_bytes_left(v vouchers) RETURNS bigint
LANGUAGE sql STABLE AS $$
    SELECT CASE WHEN v.terms->>'data_limit_bytes' IS NULL THEN NULL
                ELSE GREATEST(0, (v.terms->>'data_limit_bytes')::bigint - v.used_bytes) END
$$;

-- Login decision (SDD 6.1) ------------------------------------------------------------
CREATE VIEW radius_devices AS
SELECT d.id AS device_id, d.business_id, d.location_id, addr.ip AS nas_ip
FROM network_devices d
CROSS JOIN LATERAL (VALUES (d.tunnel_ip), (d.tunnel_ip_secondary)) AS addr(ip)
WHERE d.status <> 'removed';

CREATE VIEW radius_usable AS
SELECT v.id AS voucher_id, v.code AS username, rd.nas_ip, rd.device_id, v.terms,
       voucher_seconds_left(v) AS seconds_left, voucher_bytes_left(v) AS bytes_left
FROM vouchers v
JOIN businesses b ON b.id = v.business_id AND b.status = 'active'
JOIN radius_devices rd ON rd.business_id = v.business_id
JOIN locations l ON l.id = rd.location_id AND l.status = 'active'
JOIN package_locations pl ON pl.package_id = v.package_id AND pl.location_id = rd.location_id
WHERE v.status IN ('available', 'allocated', 'sold', 'active')
  AND (v.expires_at IS NULL OR v.expires_at > now())
  AND (v.first_login_at IS NOT NULL OR v.activation_deadline_at IS NULL
       OR v.activation_deadline_at > now())
  AND voucher_seconds_left(v) > 0
  AND (voucher_bytes_left(v) IS NULL OR voucher_bytes_left(v) > 0);

CREATE VIEW radius_check AS
SELECT username, nas_ip, 'Cleartext-Password'::text AS attribute, ':='::text AS op,
       username AS value
FROM radius_usable
UNION ALL
SELECT username, nas_ip, 'Simultaneous-Use', ':=', terms->>'device_limit'
FROM radius_usable;

-- Reply attributes (SDD 6.2). Mikrotik-Rate-Limit is rx/tx from the router's side:
-- the router receives the customer's upload.
CREATE VIEW radius_reply AS
SELECT username, nas_ip, 'Session-Timeout'::text AS attribute, ':='::text AS op,
       GREATEST(60, seconds_left)::text AS value
FROM radius_usable
UNION ALL
SELECT username, nas_ip, 'Idle-Timeout', ':=', '600'
FROM radius_usable WHERE terms->>'time_counting' = 'connected'
UNION ALL
SELECT username, nas_ip, 'Mikrotik-Rate-Limit', ':=',
       (terms->>'upload_kbps') || 'k/' || (terms->>'download_kbps') || 'k'
FROM radius_usable
UNION ALL
SELECT username, nas_ip, 'Mikrotik-Total-Limit', ':=', (bytes_left % 4294967296)::text
FROM radius_usable WHERE bytes_left IS NOT NULL
UNION ALL
SELECT username, nas_ip, 'Mikrotik-Total-Limit-Gigawords', ':=', (bytes_left / 4294967296)::text
FROM radius_usable WHERE bytes_left IS NOT NULL
UNION ALL
SELECT username, nas_ip, 'Port-Limit', ':=', terms->>'device_limit'
FROM radius_usable
UNION ALL
SELECT username, nas_ip, 'Acct-Interim-Interval', ':=', '300'
FROM radius_usable;

-- Router secrets for FreeRADIUS dynamic clients (FR-139, FR-140).
CREATE OR REPLACE FUNCTION radius_client_secret(addr inet, key text) RETURNS text
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT pgp_sym_decrypt(d.radius_secret_enc, key)
    FROM network_devices d
    WHERE (d.tunnel_ip = addr OR d.tunnel_ip_secondary = addr)
      AND d.status <> 'removed'
      AND d.radius_secret_enc IS NOT NULL
    LIMIT 1
$$;

-- FR-145: 5 rejected logins from one phone at one router refuse it for a while.
CREATE OR REPLACE FUNCTION radius_device_locked(mac text, nas inet) RETURNS boolean
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = public AS $$
    SELECT count(*) >= 5
    FROM radpostauth
    WHERE nasipaddress = nas AND callingstationid = mac AND reply = 'Access-Reject'
      AND authdate > now() - interval '15 minutes'
$$;

-- Accounting triggers (SDD 6.3) --------------------------------------------------------
CREATE OR REPLACE FUNCTION radacct_link_row() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
DECLARE
    dev record;
BEGIN
    SELECT d.id, d.business_id INTO dev
    FROM network_devices d
    WHERE d.tunnel_ip = NEW.nasipaddress OR d.tunnel_ip_secondary = NEW.nasipaddress
    LIMIT 1;
    IF FOUND THEN
        NEW.device_id := dev.id;
        NEW.business_id := dev.business_id;
        SELECT v.id INTO NEW.voucher_id
        FROM vouchers v
        WHERE v.code = upper(NEW.username) AND v.business_id = dev.business_id;
    END IF;
    RETURN NEW;
END
$$;

CREATE TRIGGER radacct_link_row
    BEFORE INSERT ON radacct
    FOR EACH ROW EXECUTE FUNCTION radacct_link_row();

CREATE OR REPLACE FUNCTION radacct_first_login() RETURNS trigger
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public AS $$
BEGIN
    IF NEW.voucher_id IS NOT NULL THEN
        PERFORM set_config('smarthotspot.event_reason', 'first_login', true);
        UPDATE vouchers v
        SET first_login_at = NEW.acctstarttime,
            expires_at = NEW.acctstarttime + make_interval(secs => (
                CASE WHEN v.terms->>'time_counting' = 'elapsed'
                          AND v.terms->>'usage_seconds' IS NOT NULL
                     THEN LEAST((v.terms->>'usage_seconds')::bigint,
                                (v.terms->>'validity_seconds')::bigint)
                     ELSE (v.terms->>'validity_seconds')::bigint END)::double precision),
            status = 'active',
            sold_at = COALESCE(v.sold_at, NEW.acctstarttime),
            channel = COALESCE(v.channel, 'printed'),
            updated_at = now()
        WHERE v.id = NEW.voucher_id
          AND v.first_login_at IS NULL
          AND v.status IN ('available', 'allocated', 'sold');
        PERFORM set_config('smarthotspot.event_reason', '', true);
    END IF;
    RETURN NULL;
END
$$;

CREATE TRIGGER radacct_first_login
    AFTER INSERT ON radacct
    FOR EACH ROW EXECUTE FUNCTION radacct_first_login();
"""

BACKWARD = r"""
DROP TRIGGER IF EXISTS radacct_first_login ON radacct;
DROP TRIGGER IF EXISTS radacct_link_row ON radacct;
DROP FUNCTION IF EXISTS radacct_first_login();
DROP FUNCTION IF EXISTS radacct_link_row();
DROP FUNCTION IF EXISTS radius_device_locked(text, inet);
DROP FUNCTION IF EXISTS radius_client_secret(inet, text);
DROP VIEW IF EXISTS radius_reply;
DROP VIEW IF EXISTS radius_check;
DROP VIEW IF EXISTS radius_usable;
DROP VIEW IF EXISTS radius_devices;
DROP FUNCTION IF EXISTS voucher_bytes_left(vouchers);
DROP FUNCTION IF EXISTS voucher_seconds_left(vouchers, timestamptz);
DROP TABLE IF EXISTS radpostauth;
DROP FUNCTION IF EXISTS radacct_ensure_partitions(int);
DROP TABLE IF EXISTS radacct;
"""


class Migration(migrations.Migration):
    dependencies = [
        ("vouchers", "0002_status_triggers"),
        ("devices", "0003_host_index_sequence"),
        ("catalog", "0002_initial"),
        ("locations", "0001_initial"),
        ("tenancy", "0001_initial"),
    ]

    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
