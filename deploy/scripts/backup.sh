#!/bin/sh
# Nightly base backup to object storage with WAL-G; WAL is archived continuously by
# PostgreSQL (postgres/conf.d/smarthotspot.conf). Together they restore to any moment
# in the last 30 days (SDD 12.5, NFR-044).
#   cron on server 1, as postgres:  30 1 * * *  /srv/smarthotspot/app/deploy/scripts/backup.sh
# /etc/wal-g/env holds WALG_S3_PREFIX (a bucket at a different provider), its keys and
# WALG_LIBSODIUM_KEY (client-side encryption). Readable by postgres only.
set -eu
envdir /etc/wal-g/env wal-g backup-push /var/lib/postgresql/16/main
envdir /etc/wal-g/env wal-g delete retain FULL 30 --confirm
echo "base backup ok $(date -u +%FT%TZ)"
