"""One-time MikroTik set-up script (FR-138, SDD 6.5).

The owner first runs RouterOS's own Hotspot Setup on the Wi-Fi interface; this script
adds everything SmartHotspot needs and can be run again safely (it removes its own
earlier entries first). Every command follows the RouterOS v7 manual and must be
confirmed on the lab router before go-live (SDD 6.5, phase 2 gate).
"""

import re
from urllib.parse import urlparse

from django.conf import settings
from django.utils import timezone

from .addressing import address_for

TAG = "smarthotspot"


def _comment_safe(text: str) -> str:
    return re.sub(r"[^A-Za-z0-9 ._,()-]", "", text)[:60]


def portal_host() -> str:
    return urlparse(settings.PORTAL_BASE_URL).hostname or "localhost"


def login_page_url(device) -> str:
    return f"{settings.PORTAL_BASE_URL}/p/{device.location_id}/router-login.html"


def build(device, *, wg_private_key: str, radius_secret: str, api_password: str) -> str:
    servers = settings.WIREGUARD_SERVERS
    ip1 = address_for(device.host_index, 1)
    ip2 = address_for(device.host_index, 2)
    server_addresses = ",".join(f"{s['address']}/32" for s in servers)
    hosts = [portal_host(), *settings.PORTAL_WALLED_GARDEN_HOSTS]
    generated = timezone.now().strftime("%Y-%m-%d %H:%M UTC")

    lines = [
        "# SmartHotspot set-up script",
        f"# Device: {_comment_safe(device.name)}"
        f" | Location: {_comment_safe(device.location.name)} | Generated: {generated}",
        "# Run once on a MikroTik router with RouterOS v7 after IP > Hotspot > Hotspot Setup.",
        "# This script contains secrets. Do not share it or keep copies of it.",
        "{",
        ':if ([:len [/ip hotspot find]] = 0) do={ :error "SmartHotspot: run IP > Hotspot >'
        ' Hotspot Setup first" }',
        ":local hsProfile [/ip hotspot get [:pick [/ip hotspot find] 0] profile]",
        ":local hsDir [/ip hotspot profile get $hsProfile html-directory]",
        "",
        "# 1. Remove an earlier SmartHotspot set-up",
        f'/interface wireguard peers remove [find comment~"{TAG}"]',
        f'/ip address remove [find comment~"{TAG}"]',
        f'/interface wireguard remove [find name="{TAG}"]',
        f'/radius remove [find comment~"{TAG}"]',
        f'/ip hotspot walled-garden remove [find comment~"{TAG}"]',
        f'/ip hotspot walled-garden ip remove [find comment~"{TAG}"]',
        f'/ip firewall filter remove [find comment~"{TAG}"]',
        f'/user remove [find name="{TAG}"]',
        f'/user group remove [find name="{TAG}"]',
        "",
        "# 2. WireGuard tunnels to both SmartHotspot servers",
        f'/interface wireguard add name={TAG} private-key="{wg_private_key}" mtu=1420'
        f' comment="{TAG}"',
        f'/ip address add address={ip1}/16 interface={TAG} comment="{TAG}"',
        f'/ip address add address={ip2}/16 interface={TAG} comment="{TAG}"',
    ]
    for server in servers:
        lines.append(
            f"/interface wireguard peers add interface={TAG}"
            f' public-key="{server["public_key"]}"'
            f" endpoint-address={server['endpoint']} endpoint-port={server['port']}"
            f" allowed-address={server['address']}/32"
            f" persistent-keepalive={settings.WIREGUARD_KEEPALIVE_SECONDS}s"
            f' comment="{TAG} server {server["number"]}"'
        )
    lines += [
        "",
        "# 3. Accept SmartHotspot traffic (RADIUS CoA, API) only through the tunnel",
        ":if ([:len [/ip firewall filter find]] > 0) do={",
        f"  /ip firewall filter add chain=input in-interface={TAG} action=accept"
        f' comment="{TAG}" place-before=0',
        "} else={",
        f'  /ip firewall filter add chain=input in-interface={TAG} action=accept comment="{TAG}"',
        "}",
        "",
        "# 4. RADIUS: both servers, through the tunnel (FR-134, NFR-043)",
    ]
    for server, source in zip(servers, (ip1, ip2), strict=True):
        lines.append(
            f"/radius add service=hotspot address={server['address']}"
            f' secret="{radius_secret}" src-address={source} timeout=2s'
            f' comment="{TAG} server {server["number"]}"'
        )
    lines += [
        f"/radius incoming set accept=yes port={settings.RADIUS_COA_PORT}",
        "/ip hotspot profile set $hsProfile use-radius=yes radius-accounting=yes"
        " radius-interim-update=5m login-by=http-chap",
        "",
        "# 5. API user for health checks, reachable from the servers only",
        f'/user group add name={TAG} policy=read,write,api,test comment="{TAG}"',
        f'/user add name={settings.ROUTEROS_API_USER} group={TAG} password="{api_password}"'
        f' address={server_addresses} comment="{TAG}"',
        f"/ip service set api disabled=no port={settings.ROUTEROS_API_PORT}"
        f" address={server_addresses}",
        "",
        "# 6. Walled garden: the portal must open before login (FR-150)",
    ]
    for host in hosts:
        lines.append(f'/ip hotspot walled-garden add dst-host={host} comment="{TAG}"')
        lines.append(
            f'/ip hotspot walled-garden ip add dst-host={host} action=accept comment="{TAG}"'
        )
    for address in settings.PORTAL_WALLED_GARDEN_IPS:
        lines.append(
            f'/ip hotspot walled-garden ip add dst-address={address} action=accept comment="{TAG}"'
        )
    lines += [
        "",
        "# 7. Login page that sends customers to the SmartHotspot portal (SDD 6.6)",
        f'/tool fetch url="{login_page_url(device)}" dst-path=($hsDir . "/login.html")',
        "",
        ':log info "SmartHotspot set-up complete"',
        ':put "SmartHotspot set-up complete. The router appears online within 2 minutes."',
        "}",
        "",
    ]
    return "\n".join(lines)


def fetch_command(token: str) -> str:
    """One line the owner pastes into the router terminal to download and run the script."""
    url = f"{settings.PORTAL_BASE_URL}/d/setup/{token}.rsc"
    return (
        f'/tool fetch url="{url}" dst-path=smarthotspot-setup.rsc;'
        " :delay 2s; /import file-name=smarthotspot-setup.rsc;"
        " /file remove smarthotspot-setup.rsc"
    )
