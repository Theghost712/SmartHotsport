#!/bin/sh
# Monthly restore drill (NFR-044, maintenance plan). Restores the latest base backup and
# WAL into a scratch directory, starts it on port 5433, checks it, and throws it away.
# Run on server 2 (or any spare machine with PostgreSQL 16 and WAL-G), as postgres.
set -eu
SCRATCH=/var/lib/postgresql/restore-check
rm -rf "$SCRATCH"
envdir /etc/wal-g/env wal-g backup-fetch "$SCRATCH" LATEST
touch "$SCRATCH/recovery.signal"
cat >> "$SCRATCH/postgresql.auto.conf" <<CONF
restore_command = 'envdir /etc/wal-g/env wal-g wal-fetch %f %p'
recovery_target_action = 'promote'
archive_mode = off
port = 5433
CONF
/usr/lib/postgresql/16/bin/pg_ctl -D "$SCRATCH" -w -t 600 start
psql -p 5433 -d smarthotspot -Atc "SELECT count(*) FROM businesses" >/dev/null
psql -p 5433 -d smarthotspot -Atc \
  "SELECT count(*) FROM (SELECT transaction_id FROM ledger_entries GROUP BY 1 HAVING sum(amount_tzs) <> 0) x" \
  | grep -qx 0
LATEST=$(psql -p 5433 -d smarthotspot -Atc "SELECT max(created_at) FROM audit_logs")
/usr/lib/postgresql/16/bin/pg_ctl -D "$SCRATCH" -m fast stop
rm -rf "$SCRATCH"
echo "restore check ok; newest audit row in the restored copy: $LATEST"
