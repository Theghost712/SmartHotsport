"""Captive portal pages and endpoints (SDD 8.3, 9.1). No account needed; rate limited."""

import base64
import json
import secrets
import uuid
from urllib.parse import urlencode

from django.conf import settings
from django.http import Http404, HttpResponse, JsonResponse
from django.shortcuts import render
from django.utils import timezone
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_exempt
from django.views.decorators.http import require_GET, require_POST

from apps.catalog.services import offered_at
from apps.locations.models import Location

from . import services
from .strings import LANGUAGES, data_amount, duration, strings_for

PING_GIF = base64.b64decode("R0lGODlhAQABAIAAAAAAAP///yH5BAEAAAAALAAAAAABAAEAAAIBRAA7")


def _location(location_id) -> Location:
    try:
        location_id = uuid.UUID(str(location_id))
    except ValueError as exc:
        raise Http404 from exc
    location = Location.all_objects.select_related("business").filter(pk=location_id).first()
    if location is None:
        raise Http404
    return location


def _client_ip(request) -> str:
    return request.META.get("REMOTE_ADDR", "")


def _csp(response, nonce: str):
    response["Content-Security-Policy"] = (
        "default-src 'none'; style-src 'unsafe-inline'; img-src 'self' data:; "
        f"script-src 'nonce-{nonce}'; connect-src 'self'; form-action 'self'; "
        "base-uri 'none'; frame-ancestors 'none'"
    )
    return response


def _package_card(package, lang: str) -> dict:
    t = strings_for(lang)
    usage = package.usage_seconds or package.validity_seconds
    parts = [duration(usage, lang)]
    if package.data_limit_bytes:
        parts.append(data_amount(package.data_limit_bytes, lang))
    else:
        parts.append(f"Data: {t['unlimited'].lower()}")
    if package.validity_seconds > usage:
        parts.append(f"{t['validity']} {duration(package.validity_seconds, lang).lower()}")
    if package.device_limit > 1:
        parts.append(f"{package.device_limit} {t['devices']}")
    return {
        "id": str(package.id),
        "name": package.name,
        "price": f"{package.price_tzs:,}",
        "summary": " · ".join(parts),
    }


@require_GET
@never_cache
def portal_page(request, location_id):
    location = _location(location_id)
    business = location.business
    lang = request.GET.get("lang", "sw")
    if lang not in LANGUAGES:
        lang = "sw"
    t = strings_for(lang)
    params = {key: request.GET.get(key, "")[:512] for key in ("mac", "ip", "login", "dst")}
    for key in ("cid", "cch"):
        value = request.GET.get(key, "")[:128]
        params[key] = value if all(ch in "0123456789abcdefABCDEF" for ch in value) else ""
    if not params["login"].startswith(("http://", "https://")):
        params["login"] = ""
    other = dict(request.GET.items())
    other["lang"] = "en" if lang == "sw" else "sw"
    selling = services.selling_enabled(business)
    nonce = secrets.token_urlsafe(16)
    context = {
        "lang": lang,
        "t": t,
        "business": business,
        "location": location,
        "accent": business.portal_color,
        "logo_url": (
            f"/p/{location.pk}/logo.png?v={int(business.logo_updated_at.timestamp())}"
            if business.logo_updated_at
            else ""
        ),
        "packages": [_package_card(p, lang) for p in offered_at(location)],
        "selling": selling,
        "nonce": nonce,
        "other_lang_query": urlencode(other),
        "terms_url": f"/p/{location.pk}/terms?lang={lang}",
        "router_error": request.GET.get("error", "")[:200],
        "portal_data": {
            "location": str(location.pk),
            "selling": selling,
            "t": t,
            **params,
        },
    }
    return _csp(render(request, "portal/page.html", context), nonce)


@require_GET
def terms_page(request, location_id):
    location = _location(location_id)
    lang = request.GET.get("lang", "sw")
    return render(
        request,
        "portal/terms.html",
        {"business": location.business, "location": location, "lang": lang, "t": strings_for(lang)},
    )


@require_GET
def router_login_page(request, location_id):
    """The login.html each router downloads during set-up (SDD 6.6)."""
    location = _location(location_id)
    response = render(
        request,
        "portal/router-login.html",
        {
            "portal_url": services.portal_url(location),
            "ping_url": f"{settings.PORTAL_BASE_URL}/p/ping",
        },
        content_type="text/html; charset=utf-8",
    )
    return response


@require_GET
@never_cache
def ping(request):
    response = HttpResponse(PING_GIF, content_type="image/gif")
    response["Access-Control-Allow-Origin"] = "*"
    return response


def _json_body(request) -> dict:
    try:
        body = json.loads(request.body or b"{}")
    except ValueError:
        return {}
    return body if isinstance(body, dict) else {}


def _remaining_payload(result, lang="sw") -> dict:
    left = result.remaining or {}
    return {
        "seconds_left": left.get("seconds_left"),
        "bytes_left": left.get("bytes_left"),
        "time_left": duration(left.get("seconds_left"), lang),
        "data_left": data_amount(left.get("bytes_left"), lang),
    }


@csrf_exempt
@require_POST
def api_voucher_check(request):
    body = _json_body(request)
    location = _location(body.get("location_id"))
    result = services.check_voucher(
        raw_code=str(body.get("code", ""))[:32],
        location=location,
        mac=str(body.get("mac", ""))[:32],
        ip=_client_ip(request),
    )
    if not result.valid:
        status = 429 if result.reason == "locked" else 200
        return JsonResponse({"valid": False, "reason": result.reason}, status=status)
    return JsonResponse({"valid": True, **_remaining_payload(result)})


@require_GET
@never_cache
def api_voucher_remaining(request, code):
    location = _location(request.GET.get("location_id"))
    result = services.balance(raw_code=code[:32], location=location, ip=_client_ip(request))
    lang = request.GET.get("lang", "sw")
    if not result.valid:
        status = 429 if result.reason == "locked" else 404
        return JsonResponse({"reason": result.reason}, status=status)
    return JsonResponse({"status": result.voucher.status, **_remaining_payload(result, lang)})


# --- online purchase (SDD 7.1, 8.3) ------------------------------------------------


def _error(exc) -> JsonResponse:
    return JsonResponse(
        {"error": {"code": exc.code, "message": exc.message, "details": exc.details or {}}},
        status=exc.status_code,
    )


@csrf_exempt
@require_POST
def api_payment_start(request):
    from apps.core.exceptions import ServiceError
    from apps.payments import services as payments

    body = _json_body(request)
    location = _location(body.get("location_id"))
    try:
        payment, token = payments.start_payment(
            location=location,
            package_id=_uuid_or_none(body.get("package_id")),
            raw_msisdn=str(body.get("msisdn", ""))[:32],
            mac=str(body.get("mac", ""))[:32],
            ip=_client_ip(request),
            consent=body.get("consent") is True,
        )
    except ServiceError as exc:
        return _error(exc)
    return JsonResponse(
        {
            "reference": payment.reference,
            "token": token,
            "status": payment.status,
            "expires_in": max(0, round((payment.expires_at - timezone.now()).total_seconds())),
        },
        status=201,
    )


def _uuid_or_none(value):
    try:
        return uuid.UUID(str(value))
    except ValueError:
        return None


@require_GET
@never_cache
def api_payment_status(request, reference):
    from apps.payments import services as payments
    from apps.vouchers.services import format_code, remaining

    payment = payments.payment_for_portal(reference[:20], request.GET.get("token", "")[:64])
    if payment is None:
        return JsonResponse({"error": {"code": "not_found", "message": "Not found."}}, status=404)
    data = {"reference": payment.reference, "status": payment.status}
    if payment.voucher_id and payment.status == "successful":
        lang = request.GET.get("lang", "sw")
        left = remaining(payment.voucher)
        data.update(
            voucher_code=payment.voucher.code,
            voucher_code_display=format_code(payment.voucher.code),
            time_left=duration(left["seconds_left"], lang),
        )
    return JsonResponse(data)


@require_GET
def portal_logo(request, location_id):
    """The business logo for the portal page, cached by phones for a day (FR-069)."""
    location = _location(location_id)
    business = location.business
    if not business.logo_png:
        raise Http404
    response = HttpResponse(bytes(business.logo_png), content_type="image/png")
    response["Cache-Control"] = "public, max-age=86400"
    response["X-Content-Type-Options"] = "nosniff"
    return response
