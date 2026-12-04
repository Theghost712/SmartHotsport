import uuid

from django.db import models


class UUIDModel(models.Model):
    """Base model: UUID primary key so IDs in URLs cannot be guessed (SDD 5.1)."""

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)

    class Meta:
        abstract = True


class TimeStampedModel(UUIDModel):
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        abstract = True
