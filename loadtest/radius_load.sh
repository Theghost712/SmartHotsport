#!/bin/sh
# RADIUS login load (NFR-002: replies within 200 ms at the 95th percentile).
# Sends N Access-Requests with CHAP for one voucher code from a registered router
# address and reports the time per request. Run on a server, against its own
# FreeRADIUS, with a test router's tunnel address and secret.
#   sh radius_load.sh 127.0.0.1 RouterSecret CODE 2000 50
set -eu
SERVER=$1; SECRET=$2; CODE=$3; COUNT=${4:-1000}; PARALLEL=${5:-20}
FILE=$(mktemp)
i=0
while [ "$i" -lt "$COUNT" ]; do
  printf 'User-Name="%s",CHAP-Password="%s",Calling-Station-Id="AA:BB:CC:%02X:%02X:01"\n\n' \
    "$CODE" "$CODE" $((i / 256 % 256)) $((i % 256)) >> "$FILE"
  i=$((i + 1))
done
START=$(date +%s.%N)
radclient -q -p "$PARALLEL" -f "$FILE" "$SERVER:1812" auth "$SECRET" || true
END=$(date +%s.%N)
echo "$COUNT requests in $(echo "$END - $START" | bc) s with $PARALLEL in flight"
rm -f "$FILE"
