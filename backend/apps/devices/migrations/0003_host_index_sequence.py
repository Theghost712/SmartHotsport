"""Sequence for tunnel host numbers (SDD 6.4). Numbers are never reused."""

from django.db import migrations


class Migration(migrations.Migration):
    dependencies = [("devices", "0002_initial")]

    operations = [
        migrations.RunSQL(
            "CREATE SEQUENCE IF NOT EXISTS network_device_host_seq START 2",
            "DROP SEQUENCE IF EXISTS network_device_host_seq",
        )
    ]
