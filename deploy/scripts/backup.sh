#!/bin/sh
# Nightly logical backup of the primary database, encrypted and copied off-site
# (SDD 12.5). Physical continuity is the streaming replica on server 2; this file is
# the restore point for mistakes and disasters.
#   Runs from cron on server 2 at 01:30:  30 1 * * * /srv/smarthotspot/app/deploy/scripts/backup.sh
# Needs: PGHOST/PGUSER/PGPASSWORD (read-only role), BACKUP_GPG_RECIPIENT, BACKUP_REMOTE
# (an rclone remote such as "b2:smarthotspot-backups"), in /etc/smarthotspot/backup.env.
set -eu
. /etc/smarthotspot/backup.env
STAMP=$(date -u +%Y%m%dT%H%MZ)
DIR=/var/backups/smarthotspot
mkdir -p "$DIR"
FILE="$DIR/smarthotspot-$STAMP.dump"
pg_dump --format=custom --no-owner --dbname=smarthotspot --file="$FILE"
gpg --batch --yes --recipient "$BACKUP_GPG_RECIPIENT" --output "$FILE.gpg" --encrypt "$FILE"
rm -f "$FILE"
rclone copy "$FILE.gpg" "$BACKUP_REMOTE/daily/"
# Keep 7 local copies; the remote keeps 30 daily and 12 monthly by its lifecycle rule.
ls -1t "$DIR"/*.gpg | tail -n +8 | xargs -r rm -f
echo "backup ok $STAMP"
