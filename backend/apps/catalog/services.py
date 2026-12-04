from django.db import transaction

from apps.audit import services as audit
from apps.core.exceptions import ServiceError
from apps.locations.models import Location

from .models import Package, PackageLocation

TERMS_FIELDS = (
    "name",
    "description",
    "price_tzs",
    "usage_seconds",
    "time_counting",
    "validity_seconds",
    "activation_deadline_days",
    "data_limit_bytes",
    "download_kbps",
    "upload_kbps",
    "device_limit",
    "status",
)


def get_package(business, package_id) -> Package:
    package = Package.objects.for_business(business).filter(pk=package_id).first()
    if package is None:
        raise ServiceError("not_found", "Package not found.", status_code=404)
    return package


def _validate(values: dict) -> None:
    usage = values.get("usage_seconds")
    validity = values.get("validity_seconds")
    if usage is not None and validity is not None and usage > validity:
        raise ServiceError(
            "usage_exceeds_validity",
            "Usage time cannot be longer than the validity period.",
            status_code=400,
        )


def _resolve_locations(business, location_ids) -> list[Location]:
    ids = set(location_ids)
    locations = list(Location.objects.for_business(business).filter(pk__in=ids))
    if len(locations) != len(ids):
        raise ServiceError(
            "unknown_location", "One or more locations do not exist.", status_code=400
        )
    return locations


def _set_locations(package: Package, locations: list[Location]) -> None:
    wanted = {location.pk for location in locations}
    existing = PackageLocation.objects.for_business(package.business_id).filter(package=package)
    existing.exclude(location_id__in=wanted).delete()
    have = set(existing.values_list("location_id", flat=True))
    PackageLocation.all_objects.bulk_create(
        [
            PackageLocation(business_id=package.business_id, package=package, location=location)
            for location in locations
            if location.pk not in have
        ]
    )


@transaction.atomic
def create_package(*, actor, business, data, request=None) -> Package:
    data = dict(data)
    location_ids = data.pop("location_ids", [])
    _validate(data)
    locations = _resolve_locations(business, location_ids)
    package = Package.objects.create(business=business, **data)
    _set_locations(package, locations)
    audit.record(
        "package.created",
        actor=actor,
        business=business,
        obj=package,
        request=request,
        details={"price_tzs": package.price_tzs},
    )
    return package


@transaction.atomic
def update_package(*, actor, package: Package, data, request=None) -> Package:
    if package.status == Package.Status.ARCHIVED:
        raise ServiceError(
            "package_archived", "An archived package cannot be changed.", status_code=409
        )
    data = dict(data)
    location_ids = data.pop("location_ids", None)
    before = {field: getattr(package, field) for field in data if field in TERMS_FIELDS}
    for field, value in data.items():
        if field in TERMS_FIELDS:
            setattr(package, field, value)
    _validate({f: getattr(package, f) for f in ("usage_seconds", "validity_seconds")})
    package.save()
    if location_ids is not None:
        _set_locations(package, _resolve_locations(package.business, location_ids))
    after = {field: getattr(package, field) for field in before}
    action = (
        "package.price_changed"
        if before.get("price_tzs", package.price_tzs) != (package.price_tzs)
        else "package.updated"
    )
    audit.record(
        action,
        actor=actor,
        business=package.business,
        obj=package,
        request=request,
        details={"before": before, "after": after, "location_ids": location_ids},
    )
    return package


@transaction.atomic
def archive_package(*, actor, package: Package, request=None) -> Package:
    if package.status != Package.Status.ARCHIVED:
        package.status = Package.Status.ARCHIVED
        package.save(update_fields=["status", "updated_at"])
        audit.record(
            "package.archived", actor=actor, business=package.business, obj=package, request=request
        )
    return package


def offered_at(location) -> list[Package]:
    """Active packages a location sells, cheapest first (portal, FR-059)."""
    return list(
        Package.objects.for_business(location.business_id)
        .filter(status=Package.Status.ACTIVE, offers__location=location)
        .order_by("price_tzs", "name")
    )
