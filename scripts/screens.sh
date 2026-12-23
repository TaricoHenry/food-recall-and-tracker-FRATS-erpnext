#!/bin/bash
# Presses every button in Chrome, on the test site. Needs Node and Google Chrome. Run scripts/test.sh once first.
#   scripts/screens.sh                   every screen once
#   MBPS=10 RUNS=5 scripts/screens.sh    five times on a slow line, each step under 10 seconds (NFR-P5)
#   scripts/screens.sh speed.mjs         100 traces and 15 PDF exports, timed on screen (NFR-P2, NFR-P3)
#   scripts/screens.sh signin.mjs        sign-in, lock, idle time and HTTPS. About 22 minutes, nearly all of it waiting.
set -euo pipefail
cd "$(dirname "$0")/.."
set -a; . ./.env; set +a
. scripts/testweb.sh
if [ "${1:-}" = speed.mjs ]; then
  echo "Making recalls of 100, 250 and 500 lines (only the first time)…"
  BIG="$(docker compose run --rm -T backend bench --site fdirt-test.localhost execute fdirt.tests.load_data.big 2>/dev/null | sed -n 's/^BIG //p')"; export BIG
fi
cd browser
[ -d node_modules ] || npm install --silent --no-audit --no-fund
node "${1:-screens.mjs}"
