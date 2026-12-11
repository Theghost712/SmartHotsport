"""Audit rows stay append-only, except that the daily retention job may delete rows
older than 24 months (SRS 4.7). It must ask for it explicitly with a transaction-local
setting, so ordinary code still cannot delete or edit audit history."""

from django.db import migrations

FORWARD = """
CREATE OR REPLACE FUNCTION audit_logs_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE'
       AND current_setting('smarthotspot.retention', true) = 'on'
       AND OLD.created_at < now() - interval '730 days' THEN
        RETURN OLD;
    END IF;
    RAISE EXCEPTION 'audit_logs is append-only' USING ERRCODE = 'restrict_violation';
END
$$;
DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
CREATE TRIGGER audit_logs_append_only
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION audit_logs_guard();
"""

BACKWARD = """
DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;
CREATE TRIGGER audit_logs_append_only
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();
DROP FUNCTION IF EXISTS audit_logs_guard();
"""


class Migration(migrations.Migration):
    dependencies = [("audit", "0002_audit_logs_append_only")]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
