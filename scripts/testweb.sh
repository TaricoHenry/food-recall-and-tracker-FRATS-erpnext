# Sourced by the network checks. Runs a second web server for the test site at https://127.0.0.1:8013 until the script ends.
TEST_PORT="${TEST_PORT:-8013}"; TEST_WEB="fdirt-erpnext-testweb-$TEST_PORT"
export SITE_URL="https://127.0.0.1:$TEST_PORT"
docker rm -f "$TEST_WEB" >/dev/null 2>&1 || true
docker compose run -d --no-deps --name "$TEST_WEB" -p "127.0.0.1:$TEST_PORT:8080" -e FRAPPE_SITE_NAME_HEADER=fdirt-test.localhost web >/dev/null 2>&1
trap 'docker rm -f "$TEST_WEB" >/dev/null 2>&1' EXIT
for _ in $(seq 40); do curl -kfs "$SITE_URL/api/method/ping" >/dev/null && break; sleep 0.5; done
curl -kfs "$SITE_URL/api/method/ping" >/dev/null || { echo "The test web server did not start."; exit 1; }
