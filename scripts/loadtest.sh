#!/bin/bash
# Checks sign-in rules, clashing requests, speed and many people at once, on the test site. About two minutes.
#   PEOPLE=70 SECONDS_=45 scripts/loadtest.sh
set -euo pipefail
cd "$(dirname "$0")/.."
export LOAD_PASSWORD="$(openssl rand -hex 12)" PEOPLE="${PEOPLE:-70}" SECONDS_="${SECONDS_:-45}"
run() { docker compose run --rm -T -e LOAD_PASSWORD -e PEOPLE -e SECONDS="$SECONDS_" -v "$PWD/scripts:/scripts:ro" backend "$@" 2> >(grep -v "Container\|Linking" >&2); }
run bash -c '
  set -eo pipefail; site="bench --site fdirt-test.localhost execute"
  $site fdirt.tests.load_data.make | sed -n "s/^DATA //p" > /tmp/data.json
  ok=0; env/bin/python /scripts/loadtest.py /tmp/data.json || ok=1
  $site fdirt.tests.load_data.verify | tee /tmp/v; grep -q "\"wrong\": \[\]" /tmp/v || ok=1
  $site fdirt.tests.load_data.big_pdf
  exit $ok'
