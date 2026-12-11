#!/bin/sh
# Make server 2's PostgreSQL 16 a streaming replica of server 1 (SDD 3.1, 12.2).
# On server 1 first:
#   CREATE ROLE replicator WITH REPLICATION LOGIN PASSWORD '...';
#   pg_hba.conf:  host replication replicator 10.10.0.2/32 scram-sha-256
#   postgresql.conf: wal_level = replica, max_wal_senders = 5, wal_keep_size = 2GB
# Then on server 2, as root:
#   PRIMARY=10.10.0.1 sh replica-setup.sh
set -eu
PRIMARY=${PRIMARY:?set PRIMARY to server 1 private address}
DATA=/var/lib/postgresql/16/main
systemctl stop postgresql
rm -rf "$DATA"
sudo -u postgres pg_basebackup -h "$PRIMARY" -U replicator -D "$DATA" \
    --wal-method=stream --write-recovery-conf --slot=server2 --create-slot --progress
systemctl start postgresql
sudo -u postgres psql -Atc "SELECT pg_is_in_recovery()" | grep -qx t
echo "server 2 is replicating from $PRIMARY"
