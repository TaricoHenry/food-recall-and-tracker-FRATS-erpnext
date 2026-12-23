"""People and stock for scripts/loadtest.sh. Only runs on the test site."""

import json
import os

import frappe
from frappe.utils.password import update_password

from fdirt import access
from fdirt.tests.base import GEO, Case

PEOPLE = 70


def make():
	if not frappe.conf.fdirt_test_site:
		raise SystemExit("Refusing to run: this is not the test site.")
	password = os.environ["LOAD_PASSWORD"]
	c = Case()
	frappe.set_user("Administrator")
	c.n, c.count = frappe.generate_hash(length=6), 0
	roles = [access.WAREHOUSE, access.ORDERS, access.RECALL, access.MANAGER]
	people = []
	frappe.flags.in_import = True  # ERPNext allows 60 new users an hour otherwise
	for i in range(PEOPLE):
		email, role = f"load{i:02d}@example.com", roles[i % 4]
		if not frappe.db.exists("User", email):
			frappe.get_doc({"doctype": "User", "email": email, "first_name": f"Load {i}", "send_welcome_email": 0, "user_type": "System User"}).insert(ignore_permissions=True)
			frappe.get_doc({"doctype": "Location Assignment", "user": email, "role": role, "all_locations": 1}).insert(ignore_permissions=True)
		frappe.db.set_value("User", email, "enabled", 1)
		update_password(email, password)
		people.append({"user": email, "role": role})
	frappe.flags.in_import = False
	supplier, customer = c.supplier(), c.customer()
	items = []
	for _ in range(12):
		item = c.item()
		items.append({"item": item, "batches": [c.batch(item, supplier=supplier, qty=5000) for _ in range(3)]})
	# One batch with 10 left and 20 orders after it: the clash test.
	scarce = c.item()
	last = c.batch(scarce, supplier=supplier, qty=10)
	clash = [c.order(scarce, 10, customer=customer, submit=False).name for _ in range(20)]
	frappe.db.commit()
	for p in people:  # forget the last run's lock
		frappe.cache.hdel("login_failed_count", p["user"])
		frappe.cache.hdel("login_failed_time", p["user"])
	print("DATA " + json.dumps({"people": people, "supplier": supplier, "customer": customer, "items": items, "scarce": scarce, "last": last, "clash": clash, "place": GEO}))


def verify():
	"""NFR-Q1: what the ledger says must equal what every other part of the system says."""
	from fdirt import stock

	ledger = {(r.batch_no, r.warehouse): r.qty for r in frappe.db.sql("""
		select e.batch_no, b.warehouse, sum(e.qty) qty from `tabSerial and Batch Entry` e
		join `tabSerial and Batch Bundle` b on b.name = e.parent
		where b.docstatus = 1 and b.is_cancelled = 0 group by 1, 2""", as_dict=True)}
	bins = dict(frappe.db.sql("select concat(item_code, '|', warehouse), actual_qty from tabBin"))
	by_bin, wrong = {}, []
	item_of = dict(frappe.db.sql("select name, item from tabBatch"))
	for (batch, place), qty in ledger.items():
		key = f"{item_of[batch]}|{place}"
		by_bin[key] = by_bin.get(key, 0) + qty
		if qty < -0.0005:
			wrong.append(f"{batch} at {place} is below zero: {qty}")
		p = stock.position(batch, place)
		if p.reserved > p.on_hand + 0.0005:
			wrong.append(f"{batch} at {place} has {p.reserved} reserved of {p.on_hand}")
	for key in set(bins) | set(by_bin):
		if abs(bins.get(key, 0) - by_bin.get(key, 0)) > 0.0005:
			wrong.append(f"{key}: bin {bins.get(key, 0)}, ledger {by_bin.get(key, 0)}")
	print("VERIFY " + json.dumps({"checked": len(ledger), "wrong": wrong[:20]}))


def big_pdf(lines=500):
	"""NFR-P3: the PDF of a recall report with 500 customer lines."""
	import time

	from fdirt import recall

	c = Case()
	frappe.set_user("Administrator")
	c.n, c.count = frappe.generate_hash(length=6), 0
	item = c.item()
	batch = c.batch(item, qty=1000)
	order = c.order(item, 2)
	c.dispatch(order, batch, 2)
	c.confirm(batch)
	doc = frappe.get_doc("Recall Report", recall.generate_report(batch=batch)["name"])
	data = json.loads(doc.snapshot)
	data["supplied"] = data["supplied"] * lines
	doc.snapshot = json.dumps(data)
	start = time.monotonic()
	pdf = recall.make_pdf(recall.report_html(doc, for_pdf=True))
	print("PDF " + json.dumps({"lines": lines, "seconds": round(time.monotonic() - start, 2), "bytes": len(pdf), "complete": b"%%EOF" in pdf[-1024:]}))
	frappe.db.rollback()
