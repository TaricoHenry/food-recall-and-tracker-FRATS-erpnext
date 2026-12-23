#!/bin/bash
# Runs inside the app container. Safe to run again: it skips what is already done.
set -euo pipefail
cd /home/frappe/frappe-bench
ls -1 apps > sites/apps.txt
bench set-config -g db_host db >/dev/null
bench set-config -gp db_port 3306 >/dev/null
for k in redis_cache redis_queue redis_socketio; do bench set-config -g $k redis://redis:6379 >/dev/null; done
bench set-config -gp socketio_port 9000 >/dev/null
bench set-config -g webserver_host backend >/dev/null
bench set-config -gp webserver_port 8000 >/dev/null

if [ ! -f "sites/$SITE_NAME/site_config.json" ]; then
  echo "Creating the site (a few minutes)…"
  bench new-site "$SITE_NAME" --mariadb-user-host-login-scope='%' \
    --db-root-password "$DB_ROOT_PASSWORD" --admin-password "$ADMIN_PASSWORD" --install-app erpnext
fi
bench use "$SITE_NAME"
if ! bench --site "$SITE_NAME" list-apps | grep -q '^fdirt'; then
  bench --site "$SITE_NAME" install-app fdirt
else
  bench --site "$SITE_NAME" migrate
fi
bench --site "$SITE_NAME" scheduler enable
