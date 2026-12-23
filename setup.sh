#!/bin/bash
# Builds and starts everything. Safe to run again: it keeps your data and passwords.
set -euo pipefail
cd "$(dirname "$0")"
docker info >/dev/null 2>&1 || { echo "Docker is not running. Start Docker Desktop, then run this again."; exit 1; }
if [ ! -f .env ]; then
  while IFS= read -r line; do
    case "$line" in *PASSWORD=) echo "$line$(openssl rand -hex 12)";; *) echo "$line";; esac
  done < .env.example > .env
  chmod 600 .env
  echo "Made .env with new random passwords."
fi
set -a; . ./.env; set +a
scripts/certificate.sh
docker compose build backend
docker compose up -d --wait db redis
run() { docker compose run --rm -T -e SITE_NAME -e DB_ROOT_PASSWORD -e ADMIN_PASSWORD -e DEMO_PASSWORD -v "$PWD/scripts:/scripts:ro" backend "$@"; }
run bash /scripts/init-site.sh
[ "${1:-}" = "--no-demo" ] || run bench --site "$SITE_NAME" execute fdirt.setup.demo.load
docker compose up -d
docker compose restart backend worker websocket >/dev/null 2>&1
# The web server remembers the others by address, and addresses can change, so it goes last.
docker compose restart web >/dev/null 2>&1
printf 'Waiting for the web page'
for _ in $(seq 60); do
  if curl -fsk -o /dev/null "https://127.0.0.1:$WEB_PORT/login"; then echo; break; fi
  printf .; sleep 2
done
curl -fsk -o /dev/null "https://127.0.0.1:$WEB_PORT/login" || { echo; echo "It did not start. Look at: docker compose logs backend web"; exit 1; }
echo "Ready: https://127.0.0.1:$WEB_PORT"
[ ! -f certs/self-signed ] || echo "Your browser will warn that it does not know the certificate. It was made on this computer: choose Advanced, then continue."
echo "Sign in as manager@fdirt.example. The password is DEMO_PASSWORD in the .env file."
