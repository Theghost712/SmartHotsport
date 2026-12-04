"""Read access to FreeRADIUS tables. Created by migration 0001, not by the ORM."""

from django.db import models


class Radacct(models.Model):
    """One RADIUS accounting session (SDD 5.2). Partitioned by month on start time."""

    radacctid = models.BigAutoField(primary_key=True)
    acctsessionid = models.TextField()
    acctuniqueid = models.TextField()
    username = models.TextField(null=True)
    nasipaddress = models.GenericIPAddressField()
    acctstarttime = models.DateTimeField()
    acctupdatetime = models.DateTimeField(null=True)
    acctstoptime = models.DateTimeField(null=True)
    acctsessiontime = models.BigIntegerField(null=True)
    acctinputoctets = models.BigIntegerField(null=True)
    acctoutputoctets = models.BigIntegerField(null=True)
    callingstationid = models.TextField(null=True)
    calledstationid = models.TextField(null=True)
    framedipaddress = models.GenericIPAddressField(null=True)
    acctterminatecause = models.TextField(null=True)
    business_id = models.UUIDField(null=True)
    device_id = models.UUIDField(null=True)
    voucher_id = models.UUIDField(null=True)

    class Meta:
        managed = False
        db_table = "radacct"
        ordering = ["-acctstarttime"]

    @property
    def total_octets(self) -> int:
        return (self.acctinputoctets or 0) + (self.acctoutputoctets or 0)


class RadPostAuth(models.Model):
    id = models.BigAutoField(primary_key=True)
    username = models.TextField()
    reply = models.TextField()
    callingstationid = models.TextField(null=True)
    calledstationid = models.TextField(null=True)
    nasipaddress = models.GenericIPAddressField(null=True)
    authdate = models.DateTimeField()

    class Meta:
        managed = False
        db_table = "radpostauth"
