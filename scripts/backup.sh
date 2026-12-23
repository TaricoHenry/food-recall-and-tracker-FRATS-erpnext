#!/bin/bash
# Saves the records, attached files and site key to backups/<date>. Keep these private: the key opens saved passwords.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
out="backups/$(date +%Y-%m-%d_%H%M%S)"; mkdir -p "$out"; chmod 700 backups "$out"
docker compose exec -T backend bash -c "rm -rf /tmp/fdirt-backup && mkdir /tmp/fdirt-backup && bench --site '$SITE_NAME' backup --with-files --compress --backup-path /tmp/fdirt-backup >/dev/null && tar -C /tmp/fdirt-backup -cf - ." | tar -C "$out" -xf -
docker compose exec -T backend rm -rf /tmp/fdirt-backup
ls "$out"/*-database.sql.gz >/dev/null
echo "Saved in $out"
