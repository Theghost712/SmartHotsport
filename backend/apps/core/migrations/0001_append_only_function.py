from django.db import migrations

# A reusable trigger function for append-only tables (SDD 5.1). Each such table adds
# a BEFORE UPDATE OR DELETE trigger that calls it.
CREATE_FUNCTION = """
CREATE OR REPLACE FUNCTION smarthotspot_reject_modification() RETURNS trigger AS $$
BEGIN
    RAISE EXCEPTION 'table % is append-only: % is not allowed', TG_TABLE_NAME, TG_OP
        USING ERRCODE = 'restrict_violation';
END;
$$ LANGUAGE plpgsql;
"""

DROP_FUNCTION = "DROP FUNCTION IF EXISTS smarthotspot_reject_modification();"


class Migration(migrations.Migration):
    initial = True
    dependencies = []
    operations = [migrations.RunSQL(CREATE_FUNCTION, DROP_FUNCTION)]
