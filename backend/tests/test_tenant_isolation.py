"""Cross-tenant isolation suite (NFR-040, SDD 10.3).

Finds every URL that takes a ``business_id`` and calls it with every method as a
member of business A, using business B's ID. Each call must answer 404. New
business-scoped endpoints are covered automatically when they are added.
"""

import uuid

import pytest
from django.urls import URLPattern, URLResolver, get_resolver

from apps.tenancy.models import BusinessMember
from conftest import login

pytestmark = pytest.mark.django_db

METHODS = ["get", "post", "patch", "put", "delete"]


def _walk(patterns, prefix=""):
    for entry in patterns:
        if isinstance(entry, URLResolver):
            yield from _walk(entry.url_patterns, prefix + str(entry.pattern))
        elif isinstance(entry, URLPattern):
            yield prefix + str(entry.pattern)


def business_routes() -> list[str]:
    return sorted(
        route
        for route in _walk(get_resolver().url_patterns)
        if "<uuid:business_id>" in route and not route.startswith("api/v1/admin/")
    )


def _fill(route: str, business_id) -> str:
    path = route.replace("<uuid:business_id>", str(business_id))
    while "<" in path:
        start, end = path.index("<"), path.index(">")
        converter = path[start + 1 : end].split(":")[0]
        value = {"uuid": str(uuid.uuid4()), "int": "1"}.get(converter, "approve")
        path = path[:start] + value + path[end + 1 :]
    return "/" + path


def test_suite_finds_business_routes():
    routes = business_routes()
    assert len(routes) >= 3, routes  # guards against the sweep silently covering nothing


@pytest.mark.parametrize("route", business_routes())
@pytest.mark.parametrize("method", METHODS)
def test_member_of_a_cannot_reach_business_b(api, make_business, route, method):
    business_a = make_business(name="A")
    business_b = make_business(name="B")
    owner_a = BusinessMember.objects.for_business(business_a).get().user
    login(api, owner_a)
    response = getattr(api, method)(_fill(route, business_b.id), {}, format="json")
    assert response.status_code == 404, (route, method, response.status_code)


@pytest.mark.parametrize("route", business_routes())
def test_anonymous_gets_401_not_404(api, make_business, route):
    business = make_business()
    response = api.get(_fill(route, business.id))
    assert response.status_code == 401
