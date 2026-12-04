#!/bin/sh
# Install the server 2 FreeRADIUS configuration into a raddb directory.
#   sh make-secondary.sh /etc/freeradius/3.0
# Needs RADIUS_PRIMARY_DB_* in the service environment as well as RADIUS_DB_* (the
# local replica). See README.md.
set -eu
RADDB=${1:?raddb directory}
HERE=$(cd "$(dirname "$0")" && pwd)
cp "$HERE/mods-available/smarthotspot_sql" "$RADDB/mods-enabled/sql"
sed -e 's/^sql {/sql sql_primary {/' \
    -e 's/RADIUS_DB_HOST/RADIUS_PRIMARY_DB_HOST/' \
    -e 's/RADIUS_DB_PORT/RADIUS_PRIMARY_DB_PORT/' \
    "$HERE/mods-available/smarthotspot_sql" > "$RADDB/mods-enabled/sql_primary"
cp "$HERE/mods-available/smarthotspot_buffer" "$RADDB/mods-enabled/smarthotspot_buffer"
cp "$HERE/sites-available/smarthotspot-secondary" "$RADDB/sites-enabled/smarthotspot"
cp "$HERE/sites-available/smarthotspot-accounting-replay" "$RADDB/sites-enabled/"
cp "$HERE/sites-available/smarthotspot-dynamic-clients" "$RADDB/sites-enabled/"
mkdir -p "$(sed -n 's/^radacctdir = //p' "$RADDB/radiusd.conf" | sed "s#\${logdir}#/var/log/freeradius#")/smarthotspot-buffer" 2>/dev/null || true
echo "Server 2 configuration installed in $RADDB. Check it with: freeradius -C -d $RADDB"
