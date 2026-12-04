"""Roll detailed accounting older than N months into monthly totals, then drop the
month's partition (SRS 4.7: 12 months of detail, then monthly totals only)."""

from django.db import migrations

FORWARD = r"""
CREATE OR REPLACE FUNCTION radacct_retire_partitions(keep_months int DEFAULT 12)
RETURNS SETOF text LANGUAGE plpgsql AS $$
DECLARE
    cutoff date := (date_trunc('month', now() AT TIME ZONE 'UTC')
                    - make_interval(months => keep_months))::date;
    part record;
    part_month date;
BEGIN
    FOR part IN
        SELECT c.relname FROM pg_inherits i
        JOIN pg_class c ON c.oid = i.inhrelid
        JOIN pg_class p ON p.oid = i.inhparent
        WHERE p.relname = 'radacct' AND c.relname ~ '^radacct_[0-9]{4}_[0-9]{2}$'
    LOOP
        part_month := to_date(substr(part.relname, 9), 'YYYY_MM');
        IF part_month < cutoff THEN
            EXECUTE format(
                'INSERT INTO session_monthly_totals
                     (business_id, device_id, month, sessions, session_seconds,
                      input_octets, output_octets)
                 SELECT business_id, device_id, %L::date, count(*),
                        COALESCE(sum(acctsessiontime), 0),
                        COALESCE(sum(acctinputoctets), 0),
                        COALESCE(sum(acctoutputoctets), 0)
                 FROM %I GROUP BY business_id, device_id
                 ON CONFLICT ON CONSTRAINT session_monthly_totals_once DO NOTHING',
                part_month, part.relname);
            EXECUTE format('DROP TABLE %I', part.relname);
            RETURN NEXT part.relname;
        END IF;
    END LOOP;
END
$$;
"""

BACKWARD = "DROP FUNCTION IF EXISTS radacct_retire_partitions(int);"


class Migration(migrations.Migration):
    dependencies = [
        ("retention", "0001_initial"),
        ("radius", "0001_radius_schema"),
    ]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
