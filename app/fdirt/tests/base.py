"""Shared helpers. Each test starts with its own products and batches and is rolled back afterwards."""

import json
import unittest
from contextlib import contextmanager

import frappe
from frappe.utils import add_days, today

from fdirt import access, orders, recall, services, stock

GEO, LIN, NAM, BER = (f"{n} - GFD" for n in ("Georgetown", "Linden", "New Amsterdam", "Berbice"))
FAR = "2030-12-31"


class Case(unittest.TestCase):
	maxDiff = None

	def setUp(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		self.n = frappe.generate_hash(length=6)
		self.count = 0

	def tearDown(self):
		frappe.set_user("Administrator")
		frappe.db.rollback()
		frappe.clear_messages()

	# ---------------------------------------------------------------- people
	def user(self, role, warehouse=None):
		email = f"{frappe.scrub(role)}-{(warehouse or 'all').split()[0].lower()}-{self.n}@example.com"
		if not frappe.db.exists("User", email):
			frappe.flags.in_import = True  # ERPNext allows 60 new users an hour otherwise
			frappe.get_doc({"doctype": "User", "email": email, "first_name": role, "send_welcome_email": 0, "user_type": "System User"}).insert(ignore_permissions=True)
			frappe.flags.in_import = False
			frappe.get_doc({"doctype": "Location Assignment", "user": email, "role": role, "all_locations": int(not warehouse), "warehouse": warehouse}).insert(ignore_permissions=True)
		return email

	@contextmanager
	def as_role(self, role, warehouse=None):
		email, before = self.user(role, warehouse), frappe.session.user
		frappe.set_user(email)
		try:
			yield email
		finally:
			frappe.set_user(before)

	def refused(self, *words, error=Exception):
		"""assertRaises that also checks the message a person would see, and undoes partial work."""
		return _Refused(self, words, error)

	# ---------------------------------------------------------------- records
	def rid(self):
		self.count += 1
		return f"{self.n}-{self.count}"

	def item(self, expiry=True, uom="Case", name="Product"):
		self.count += 1
		return frappe.get_doc({"doctype": "Item", "item_code": f"SKU-{self.n}-{self.count}", "item_name": f"{name} {self.n}", "stock_uom": uom, "fdirt_expiry_required": int(expiry)}).insert().name

	def supplier(self, name="Supplier"):
		self.count += 1
		return frappe.get_doc({"doctype": "Supplier", "supplier_name": f"{name} {self.n} {self.count}"}).insert().name

	def customer(self, name="Customer", **extra):
		self.count += 1
		return frappe.get_doc({"doctype": "Customer", "customer_name": f"{name} {self.n} {self.count}", **extra}).insert().name

	def receive(self, item, supplier=None, code=None, qty=10, warehouse=GEO, **extra):
		self.count += 1
		args = {
			"supplier": supplier or self.supplier(), "item": item, "supplier_batch_code": code or f"C-{self.count}", "qty": qty,
			"warehouse": warehouse, "received_date": today(), "delivery_reference": f"DEL-{self.n}-{self.count}", "uom": frappe.db.get_value("Item", item, "stock_uom"),
			"expiry_date": FAR if frappe.db.get_value("Item", item, "fdirt_expiry_required") else None, "request_id": self.rid(), **extra,
		}
		return services.receive_delivery(**args)

	def batch(self, *args, **kwargs):
		return self.receive(*args, **kwargs)["batch"]

	def order(self, item, qty, warehouse=GEO, customer=None, submit=True):
		lines = item if isinstance(item, list) else [(item, qty)]
		doc = frappe.get_doc({
			"doctype": "Sales Order", "customer": customer or self.customer(), "transaction_date": today(), "delivery_date": add_days(today(), 7), "set_warehouse": warehouse,
			"items": [{"item_code": i, "qty": q, "warehouse": warehouse} for i, q in lines],
		}).insert()
		if submit:
			doc.submit()
		return frappe.get_doc("Sales Order", doc.name)

	def transfer(self, batch, qty, source=GEO, target=LIN, got=None):
		sent = services.send_transfer(batch=batch, from_warehouse=source, to_warehouse=target, qty=qty, request_id=self.rid())
		if got is not False:
			services.confirm_transfer(transfer=sent["name"], qty=qty if got is None else got, request_id=self.rid())
		return sent["name"]

	def dispatch(self, order, batch, qty, warehouse=GEO, line=0, request_id=None):
		return orders.dispatch_order(
			order=order.name, request_id=request_id or self.rid(),
			lines=json.dumps([{"line": order.items[line].name, "batch": batch, "warehouse": warehouse, "qty": qty}]),
		)

	def flag(self, batch, warehouse=GEO, reason="Smells wrong"):
		return recall.flag_batch(batch=batch, warehouse=warehouse, reason=reason, request_id=self.rid())["name"]

	def confirm(self, batch, warehouse=GEO):
		issue = self.flag(batch, warehouse)
		recall.decide_issue(issue=issue, decision="Confirm Recall", reason="Supplier confirmed", request_id=self.rid())
		return issue

	# ---------------------------------------------------------------- facts
	def at(self, batch, warehouse=GEO):
		p = stock.position(batch, warehouse)
		return {"on_hand": p.on_hand, "held": p.held, "reserved": p.reserved, "available": p.available, "status": p.status}

	def have(self, batch, warehouse=GEO):
		return stock.on_hand([batch]).get((batch, warehouse), 0)

	def line(self, order, i=0):
		r = frappe.get_doc("Sales Order", order.name).items[i]
		return {"ordered": r.qty, "reserved": r.fdirt_reserved, "unallocated": r.fdirt_unallocated, "dispatched": r.fdirt_dispatched, "outstanding": r.fdirt_outstanding}

	def status(self, order):
		return frappe.db.get_value("Sales Order", order.name, "fdirt_status")

	def booked(self, order):
		return {r.batch: r.qty for r in orders.open_reservations(order.name)}


class _Refused:
	def __init__(self, case, words, error):
		self.case, self.words, self.error = case, words, error

	def __enter__(self):
		frappe.db.savepoint("refused")
		return self

	def __exit__(self, kind, value, _tb):
		if kind is None:
			self.case.fail("It was allowed, but should have been refused")
		if not issubclass(kind, self.error):
			return False
		frappe.db.rollback(save_point="refused")
		self.message = str(value)
		for word in self.words:
			self.case.assertIn(str(word), self.message)
		frappe.clear_messages()
		return True


__all__ = ["BER", "FAR", "GEO", "LIN", "NAM", "Case", "access", "json", "orders", "recall", "services", "stock"]
