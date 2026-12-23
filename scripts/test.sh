#!/bin/bash
# Runs the automated tests on their own site. Your records are not touched.
#   scripts/test.sh            all tests
#   scripts/test.sh recall     one file (requirements, use_cases, quality, records_receiving, stock, orders, recall, access)
#   scripts/test.sh --fresh    remake the test site first
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
run() { docker compose run --rm -T -e SITE_NAME -e DB_ROOT_PASSWORD -e ADMIN_PASSWORD -v "$PWD/scripts:/scripts:ro" backend "$@"; }
fresh=0; [ "${1:-}" = "--fresh" ] && { fresh=1; shift; }
run test -f sites/fdirt-test.localhost/site_config.json || fresh=1
if [ $fresh = 1 ]; then echo "Making the test site…"; run bash /scripts/test-site.sh; fi
run bench --site fdirt-test.localhost migrate >/dev/null
run bench --site fdirt-test.localhost execute fdirt.tests.run.run --kwargs "{\"only\":\"${1:-}\"}"
