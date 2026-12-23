#!/bin/bash
# Runs while the image is built. Turns on HTTPS in the web server's own template.
set -euo pipefail
conf=/templates/nginx/frappe.conf.template
python3 - "$conf" <<'EOF'
import sys

path = sys.argv[1]
text = open(path).read()
listen = "\tlisten ${NGINX_LISTEN_PORT};\n"
assert text.count(listen) == 1, "The web server template changed; check scripts/https.sh"
text = text.replace(listen, """\tlisten ${NGINX_LISTEN_PORT} ssl;
\tssl_certificate /certs/server.crt;
\tssl_certificate_key /certs/server.key;
\tssl_protocols TLSv1.2 TLSv1.3;
\tssl_session_cache shared:fdirt:5m;
\terror_page 497 =307 https://$fdirt_host$request_uri;
""")
# Other programs also use http://localhost with cookies of the same name. 127.0.0.1 keeps ours apart.
text += """
map $http_host $fdirt_host {
\tdefault $http_host;
\t"~*^localhost(?<fdirt_port>:[0-9]+)?$" 127.0.0.1$fdirt_port;
}
"""
open(path, "w").write(text)
EOF
# This header would force HTTPS on every other program at the same address. Put it back for a real web address.
sed -i '/Strict-Transport-Security/d' /etc/nginx/snippets/security_headers.conf
