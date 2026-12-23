#!/bin/bash
# Real people over HTTPS against the test site: clashing requests, speed and many at once. About two minutes.
#   scripts/loadtest.sh                                     70 people for 45 seconds, working fast
#   PEOPLE=10 SECONDS_=1800 scripts/loadtest.sh             10 people for 30 minutes (NFR-P1)
#   PEOPLE=70 SECONDS_=21600 THINK=12 scripts/loadtest.sh   70 people for 6 hours, 12 seconds between steps (NFR-P4)
set -euo pipefail
cd "$(dirname "$0")/.."
export TEST_PORT="${TEST_PORT:-8014}"
. scripts/testweb.sh
export LOAD_PASSWORD="$(openssl rand -hex 12)" PEOPLE="${PEOPLE:-70}" SECONDS_="${SECONDS_:-45}" THINK="${THINK:-2}"
run() { docker compose run --rm -T -e LOAD_PASSWORD -e PEOPLE -e THINK -e SECONDS="$SECONDS_" -e BASE="https://$TEST_WEB:8080" -v "$PWD/scripts:/scripts:ro" backend "$@" 2> >(grep -v "Container\|Linking" >&2); }
run bash -c '
  set -eo pipefail; site="bench --site fdirt-test.localhost execute"
  $site fdirt.tests.load_data.make | sed -n "s/^DATA //p" > /tmp/data.json
  ok=0; env/bin/python -u /scripts/loadtest.py /tmp/data.json || ok=1
  $site fdirt.tests.load_data.verify | tee /tmp/v; grep -q "\"wrong\": \[\]" /tmp/v || ok=1
  exit $ok'
