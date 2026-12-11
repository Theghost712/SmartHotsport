"""Tunnel address allocation (SDD 6.4).

A router's host number N gives it the N-th usable address in each server's /16, so
both addresses share a host part (10.88.4.17 and 10.89.4.17). Host numbers come from
a database sequence and are never reused.
"""

import ipaddress

from django.conf import settings
from django.db import connection

# Addresses whose last octet is 0 or 255 are skipped to avoid confusion.
_SKIP_LAST_OCTETS = {0, 255}
_MAX_INDEX = 65534


def address_for(host_index: int, server_number: int) -> str:
    server = next(s for s in settings.WIREGUARD_SERVERS if s["number"] == server_number)
    network = ipaddress.IPv4Network(server["network"])
    return str(network.network_address + host_index)


def next_host_index() -> int:
    with connection.cursor() as cursor:
        while True:
            cursor.execute("SELECT nextval('network_device_host_seq')")
            (index,) = cursor.fetchone()
            if index > _MAX_INDEX:
                raise RuntimeError("Tunnel address space is exhausted")
            if index % 256 not in _SKIP_LAST_OCTETS:
                return index


def server_address(server_number: int) -> str:
    return next(s for s in settings.WIREGUARD_SERVERS if s["number"] == server_number)["address"]
