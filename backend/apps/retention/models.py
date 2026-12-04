"""Monthly session totals kept after detailed accounting is removed (SRS 4.7)."""

from django.db import models


class SessionMonthlyTotal(models.Model):
    """One business, router and month of sessions, rolled up before the partition is dropped."""

    business_id = models.UUIDField(null=True)
    device_id = models.UUIDField(null=True)
    month = models.DateField()
    sessions = models.BigIntegerField()
    session_seconds = models.BigIntegerField()
    input_octets = models.BigIntegerField()
    output_octets = models.BigIntegerField()

    class Meta:
        db_table = "session_monthly_totals"
        constraints = [
            models.UniqueConstraint(
                fields=["business_id", "device_id", "month"],
                name="session_monthly_totals_once",
                nulls_distinct=False,
            )
        ]

    def __str__(self) -> str:
        return f"{self.month:%Y-%m} {self.device_id}"
