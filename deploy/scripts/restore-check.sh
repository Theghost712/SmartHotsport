#!/bin/sh
# Monthly restore drill (maintenance plan): restore the latest backup into a scratch
# database and run basic checks. A backup that has never been restored is a hope.
set -eu
. /etc/smarthotspot/backup.env
LATEST=$(ls -1t /var/backups/smarthotspot/*.gpg | head -1)
gpg --batch --decrypt "$LATEST" > /tmp/restore.dump
dropdb --if-exists smarthotspot_restore_check
createdb smarthotspot_restore_check
pg_restore --no-owner --dbname=smarthotspot_restore_check /tmp/restore.dump
psql -d smarthotspot_restore_check -Atc "SELECT count(*) FROM businesses" >/dev/null
psql -d smarthotspot_restore_check -Atc \
  "SELECT count(*) FROM (SELECT transaction_id FROM ledger_entries GROUP BY 1 HAVING sum(amount_tzs) <> 0) x" \
  | grep -qx 0
rm -f /tmp/restore.dump
dropdb smarthotspot_restore_check
echo "restore check ok: $LATEST"
