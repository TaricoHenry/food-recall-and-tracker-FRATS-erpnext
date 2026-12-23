#!/bin/bash
# Runs inside the app container, called by restore.sh.
set -euo pipefail
cd /home/frappe/frappe-bench
work=$(mktemp -d); trap 'rm -rf "$work"' EXIT
# The history triggers name the database user that made them, which may not exist here.
zcat /restore/*-database.sql.gz | sed -E 's/DEFINER=`[^`]+`@`[^`]+`//g' > "$work/db.sql"
files=()
for f in /restore/*-files.tgz; do
  case "$f" in *private-files.tgz) files+=(--with-private-files "$f");; *\**) ;; *) files+=(--with-public-files "$f");; esac
done
bench --site "$SITE_NAME" restore "$work/db.sql" --force --db-root-password "$DB_ROOT_PASSWORD" "${files[@]}"
# Saved passwords open only with the key they were saved under.
key=$(python3 -c "import json,glob; print(json.load(open(glob.glob('/restore/*site_config_backup.json')[0])).get('encryption_key',''))")
[ -z "$key" ] || bench --site "$SITE_NAME" set-config encryption_key "$key" >/dev/null
bench --site "$SITE_NAME" migrate
