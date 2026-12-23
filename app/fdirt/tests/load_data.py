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
	for i in range(12):
		item = c.item()
		items.append({"item": item, "batches": [c.batch(item, supplier=supplier, qty=5000 if i == 11 else 50000) for _ in range(3)]})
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


def big():
	"""NFR-P2, NFR-P3: three recalled batches with 100, 250 and 500 dispatches, each with its report. Made once and kept."""
	from fdirt import recall

	if not frappe.conf.fdirt_test_site:
		raise SystemExit("Refusing to run: this is not the test site.")
	frappe.set_user("Administrator")
	out = {}
	for lines in (100, 250, 500):
		c = Case()
		c.n, c.count = frappe.generate_hash(length=6), 0
		batch = frappe.db.get_value("Batch", {"fdirt_supplier_batch_code": f"BIG-{lines}"})
		if not batch:
			item, customers = c.item(name=f"Recall of {lines}"), [c.customer() for _ in range(40)]
			batch = c.batch(item, code=f"BIG-{lines}", qty=lines * 3)
			for i in range(lines):
				c.dispatch(c.order(item, 2, customer=customers[i % 40]), batch, 2)
				if i % 25 == 0:
					frappe.db.commit()
			c.confirm(batch)
		report = frappe.db.get_value("Recall Report", {"batch": batch}) or recall.generate_report(batch=batch)["name"]
		out[lines] = report
		frappe.db.commit()
	c, short = Case(), 100 - frappe.db.count("Batch")
	c.n, c.count = frappe.generate_hash(length=6), 0
	if short > 0:
		item, supplier = c.item(), c.supplier()
		for _ in range(short + 5):
			c.transfer(c.batch(item, supplier, qty=20), 5)
		frappe.db.commit()
	recent = frappe.get_all("Batch", filters={"fdirt_supplier_batch_code": ("not like", "BIG-%")}, pluck="name", limit=400, order_by="creation desc")
	print("BIG " + json.dumps({"reports": out, "batches": recent, "big": frappe.get_all("Batch", filters={"fdirt_supplier_batch_code": ("like", "BIG-%")}, pluck="name")}))
