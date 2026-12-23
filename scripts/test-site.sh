#!/bin/bash
# Runs inside the app container. Makes a fresh test site from a copy of the main site, so tests never touch real records.
set -euo pipefail
cd /home/frappe/frappe-bench
TEST_SITE="fdirt-test.localhost"
bench --site "$SITE_NAME" backup >/dev/null
newest=$(ls -t "$PWD/sites/$SITE_NAME"/private/backups/*-database.sql.gz | head -1)
copy=$(mktemp --suffix=.sql)
trap 'rm -f "$copy"' EXIT
# The history triggers name the database user that made them, and another site has another user.
zcat "$newest" | sed -E 's/DEFINER=`[^`]+`@`[^`]+`//g' > "$copy"
bench new-site "$TEST_SITE" --force --mariadb-user-host-login-scope='%' \
  --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" --source-sql "$copy"
bench --site "$TEST_SITE" set-config -p fdirt_test_site 1
bench use "$SITE_NAME"
