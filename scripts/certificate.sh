#!/bin/bash
# Makes the HTTPS certificate in certs/ once. To use your own, put it there as server.crt and server.key.
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p certs; chmod 700 certs
if [ -f certs/server.key ] && openssl x509 -in certs/server.crt -noout -checkend 2592000 >/dev/null 2>&1; then exit 0; fi
rm -f certs/self-signed
if command -v mkcert >/dev/null && [ -f "$(mkcert -CAROOT)/rootCA-key.pem" ]; then
  # mkcert is already set up here, so browsers on this computer trust what it makes.
  mkcert -cert-file certs/server.crt -key-file certs/server.key 127.0.0.1 localhost ::1 >/dev/null 2>&1
else
  openssl req -x509 -newkey rsa:2048 -nodes -days 825 -subj "/CN=127.0.0.1" \
    -addext "subjectAltName=IP:127.0.0.1,DNS:localhost" -keyout certs/server.key -out certs/server.crt 2>/dev/null
  touch certs/self-signed
fi
chmod 644 certs/server.crt; chmod 640 certs/server.key
echo "Made the HTTPS certificate in certs/."
