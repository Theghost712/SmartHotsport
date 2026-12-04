from django.db import migrations

FORWARD = """
CREATE TRIGGER payment_events_append_only
    BEFORE UPDATE OR DELETE ON payment_events
    FOR EACH ROW EXECUTE FUNCTION smarthotspot_reject_modification();
"""

BACKWARD = "DROP TRIGGER IF EXISTS payment_events_append_only ON payment_events;"


class Migration(migrations.Migration):
    dependencies = [
        ("payments", "0001_initial"),
        ("core", "0001_append_only_function"),
    ]
    operations = [migrations.RunSQL(FORWARD, BACKWARD)]
