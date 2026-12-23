# ERPNext 16 plus the FDIRT app. Pinned so a rebuild gives the same ERPNext.
FROM frappe/erpnext:v16.63.0

COPY --chown=frappe:root app /home/frappe/frappe-bench/apps/fdirt
RUN env/bin/python -m pip install --no-cache-dir --no-deps -e apps/fdirt \
 && printf '\nfdirt\n' >> sites/apps.txt \
 && ln -s /home/frappe/frappe-bench/apps/fdirt/fdirt/public assets/fdirt

# Browsers only get HTTPS (NFR-SEC5). A plain http:// link on the same port is sent on to it.
USER root
COPY scripts/https.sh /usr/local/bin/fdirt-https
RUN bash /usr/local/bin/fdirt-https
USER frappe
