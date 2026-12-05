#!/bin/sh
# Keep this server's WireGuard peers equal to the registered routers (SDD 6.4).
# Runs every minute from wireguard-sync.timer:  wireguard-sync.sh 1   (or 2 on server 2)
#
# /etc/wireguard/wg-routers.conf holds only [Interface] (PrivateKey, ListenPort = 51820,
# Address = 10.88.0.1/16 or 10.89.0.1/16). Router peers come from the database: on
# server 2 that is the local replica, so peers keep loading while server 1 is down.
set -eu
SERVER=${1:?usage: wireguard-sync.sh 1|2}
IFACE=wg-routers
TAG=$(cat /etc/smarthotspot/release-tag)
PEERS=$(mktemp)
CONF=$(mktemp)
trap 'rm -f "$PEERS" "$CONF"' EXIT

# If the database cannot be read, stop here: never replace good peers with none.
docker run --rm --network host --env-file /etc/smarthotspot/env -e DB_HOST=127.0.0.1 \
    "ghcr.io/theghost712/smarthotspot-backend:$TAG" \
    python manage.py wireguard_peers --server "$SERVER" > "$PEERS"

wg-quick strip "$IFACE" > "$CONF"
cat "$PEERS" >> "$CONF"
wg syncconf "$IFACE" "$CONF"
