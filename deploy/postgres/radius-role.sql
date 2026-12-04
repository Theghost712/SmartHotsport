-- Database role for FreeRADIUS (SDD 6.1, least privilege).
-- Run as the database owner after migrations. Replace the password first.
--
--   psql -d smarthotspot -v radius_password="'...'" -f radius-role.sql

CREATE ROLE smarthotspot_radius LOGIN PASSWORD :radius_password;

GRANT CONNECT ON DATABASE smarthotspot TO smarthotspot_radius;
GRANT USAGE ON SCHEMA public TO smarthotspot_radius;

-- Login decision: views run with their owner's rights, so no table access is needed.
GRANT SELECT ON radius_check, radius_reply TO smarthotspot_radius;
GRANT EXECUTE ON FUNCTION radius_client_secret(inet, text) TO smarthotspot_radius;
GRANT EXECUTE ON FUNCTION radius_device_locked(text, inet) TO smarthotspot_radius;

-- Accounting and login log.
GRANT SELECT, INSERT, UPDATE ON radacct TO smarthotspot_radius;
GRANT USAGE ON SEQUENCE radacct_radacctid_seq TO smarthotspot_radius;
GRANT INSERT ON radpostauth TO smarthotspot_radius;
GRANT USAGE ON SEQUENCE radpostauth_id_seq TO smarthotspot_radius;

-- Statement logging would print the RADIUS secret key (docs/adr/0001).
ALTER ROLE smarthotspot_radius SET log_statement = 'none';
