from django.db import migrations

CREATE_TRIGGER = """
CREATE TRIGGER audit_logs_append_only
    BEFORE UPDATE OR DELETE ON audit_logs
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();
"""

DROP_TRIGGER = "DROP TRIGGER IF EXISTS audit_logs_append_only ON audit_logs;"


class Migration(migrations.Migration):
    dependencies = [
        ("audit", "0001_initial"),
        ("core", "0001_append_only_function"),
    ]
    operations = [migrations.RunSQL(CREATE_TRIGGER, DROP_TRIGGER)]
