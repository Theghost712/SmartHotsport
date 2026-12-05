"""Business logos for the captive portal (FR-069, SDD 10.5).

Only PNG or JPEG up to 500 KB is accepted, and it is decoded and re-encoded as a
small PNG, so nothing the owner uploaded is ever served as-is.
"""

from io import BytesIO

from django.utils import timezone
from PIL import Image, UnidentifiedImageError

from apps.audit import services as audit
from apps.core.exceptions import ServiceError

MAX_UPLOAD = 500 * 1024
BOX = (480, 160)
Image.MAX_IMAGE_PIXELS = 25_000_000  # refuse decompression bombs early


def set_logo(*, actor, business, upload, request=None) -> None:
    if upload is None:
        raise ServiceError("validation_error", "Choose a PNG or JPEG file.")
    if upload.size > MAX_UPLOAD:
        raise ServiceError("logo_too_large", "The logo must be 500 KB or smaller.")
    try:
        with Image.open(upload) as image:
            if image.format not in ("PNG", "JPEG"):
                raise ServiceError("logo_format", "The logo must be a PNG or JPEG file.")
            image.load()
            image = image.convert("RGBA")
            image.thumbnail(BOX)
            out = BytesIO()
            image.save(out, format="PNG", optimize=True)
    except (UnidentifiedImageError, OSError, Image.DecompressionBombError) as exc:
        raise ServiceError("logo_format", "The file is not a readable PNG or JPEG image.") from exc
    business.logo_png = out.getvalue()
    business.logo_updated_at = timezone.now()
    business.save(update_fields=["logo_png", "logo_updated_at", "updated_at"])
    audit.record(
        "business.logo_changed",
        actor=actor,
        business=business,
        obj=business,
        request=request,
        details={"bytes": len(business.logo_png)},
    )


def remove_logo(*, actor, business, request=None) -> None:
    business.logo_png = None
    business.logo_updated_at = None
    business.save(update_fields=["logo_png", "logo_updated_at", "updated_at"])
    audit.record(
        "business.logo_removed", actor=actor, business=business, obj=business, request=request
    )
