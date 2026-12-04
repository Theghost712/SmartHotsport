from django.db import IntegrityError, transaction

from apps.audit import services as audit
from apps.core.exceptions import ServiceError

from .models import Location

EDITABLE = ("name", "address", "description", "status")


def get_location(business, location_id) -> Location:
    location = Location.objects.for_business(business).filter(pk=location_id).first()
    if location is None:
        raise ServiceError("not_found", "Location not found.", status_code=404)
    return location


@transaction.atomic
def create_location(*, actor, business, data, request=None) -> Location:
    try:
        with transaction.atomic():
            location = Location.objects.create(business=business, **data)
    except IntegrityError as exc:
        raise ServiceError(
            "location_name_taken", "A location with this name already exists.", status_code=409
        ) from exc
    audit.record("location.created", actor=actor, business=business, obj=location, request=request)
    return location


@transaction.atomic
def update_location(*, actor, location: Location, data, request=None) -> Location:
    before = {field: getattr(location, field) for field in data if field in EDITABLE}
    for field, value in data.items():
        if field in EDITABLE:
            setattr(location, field, value)
    try:
        with transaction.atomic():
            location.save()
    except IntegrityError as exc:
        raise ServiceError(
            "location_name_taken", "A location with this name already exists.", status_code=409
        ) from exc
    after = {field: getattr(location, field) for field in before}
    action = "location.updated"
    if before.get("status") != after.get("status") and "status" in before:
        action = f"location.{'activated' if location.status == 'active' else 'deactivated'}"
    audit.record(
        action,
        actor=actor,
        business=location.business,
        obj=location,
        request=request,
        details={"before": before, "after": after},
    )
    return location
