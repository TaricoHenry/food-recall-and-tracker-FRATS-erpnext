#!/bin/bash
# Puts a backup back. This REPLACES the records in the system now.
#   scripts/restore.sh backups/2026-12-23_101500
set -euo pipefail
cd "$(dirname "$0")/.."
dir="${1:?Give the backup folder, for example backups/2026-12-23_101500}"
db=$(ls "$dir"/*-database.sql.gz)
set -a; . ./.env; set +a
if [ "${2:-}" != "--yes" ]; then
  read -r -p "Replace everything in $SITE_NAME with $dir? Type yes: " ok
  [ "$ok" = yes ] || { echo "Nothing changed."; exit 1; }
fi
abs="$(cd "$dir" && pwd)"
docker compose stop web worker >/dev/null 2>&1
docker compose run --rm -T -e SITE_NAME -e DB_ROOT_PASSWORD -v "$abs:/restore:ro" -v "$PWD/scripts:/scripts:ro" backend bash /scripts/restore-site.sh
docker compose up -d >/dev/null 2>&1
docker compose restart backend worker websocket >/dev/null 2>&1
# The web server remembers the others by address, and addresses can change, so it goes last.
docker compose restart web >/dev/null 2>&1
echo "Restored from $dir"
