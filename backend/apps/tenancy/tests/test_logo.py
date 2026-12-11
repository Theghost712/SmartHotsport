"""Portal logo upload (FR-069, SDD 10.5)."""

from io import BytesIO

import pytest
from django.core.files.uploadedfile import SimpleUploadedFile
from PIL import Image

from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db


def image_file(fmt="PNG", size=(1200, 600), name="logo.png"):
    out = BytesIO()
    Image.new("RGB", size, (14, 124, 102)).save(out, format=fmt)
    return SimpleUploadedFile(name, out.getvalue(), content_type=f"image/{fmt.lower()}")


def test_owner_uploads_logo_and_portal_shows_it(api, client, hotspot):
    login(api, hotspot.owner)
    url = f"/api/v1/businesses/{hotspot.business.id}/logo"
    assert (
        api.put(url, {"logo": image_file("JPEG", name="logo.jpg")}, format="multipart").status_code
        == 204
    )
    hotspot.business.refresh_from_db()
    with Image.open(BytesIO(bytes(hotspot.business.logo_png))) as stored:
        assert stored.format == "PNG" and stored.width <= 480 and stored.height <= 160
    page = client.get(f"/p/{hotspot.location.id}/")
    assert f"/p/{hotspot.location.id}/logo.png?v=".encode() in page.content
    logo = client.get(f"/p/{hotspot.location.id}/logo.png")
    assert logo["Content-Type"] == "image/png" and logo.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert api.delete(url).status_code == 204
    assert client.get(f"/p/{hotspot.location.id}/logo.png").status_code == 404


def test_other_files_are_refused(api, hotspot):
    login(api, hotspot.owner)
    url = f"/api/v1/businesses/{hotspot.business.id}/logo"
    fake = SimpleUploadedFile("logo.png", b"<svg onload=alert(1)>", content_type="image/png")
    assert api.put(url, {"logo": fake}, format="multipart").json()["error"]["code"] == "logo_format"
    gif = image_file("GIF", name="logo.gif")
    assert api.put(url, {"logo": gif}, format="multipart").json()["error"]["code"] == "logo_format"
    big = SimpleUploadedFile("big.png", b"0" * (501 * 1024), content_type="image/png")
    assert (
        api.put(url, {"logo": big}, format="multipart").json()["error"]["code"] == "logo_too_large"
    )


def test_manager_cannot_change_logo(api, hotspot, make_user, add_member):
    manager = make_user()
    add_member(hotspot.business, manager, BusinessMember.Role.MANAGER)
    login(api, manager)
    url = f"/api/v1/businesses/{hotspot.business.id}/logo"
    assert api.put(url, {"logo": image_file()}, format="multipart").status_code == 403
