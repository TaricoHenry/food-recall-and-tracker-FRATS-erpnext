"""Fictional records to try the system with.  bench --site <site> execute fdirt.setup.demo.load

Everything goes through the same rules as the screens. Safe to repeat: it stops if the demo is already there.
"""

import json
import os

import frappe
from frappe.utils import add_days, today
from frappe.utils.password import update_password

from fdirt import access, orders, recall, services
from fdirt.setup import legacy

GEO, LIN, NAM, BER = (f"{n} - GFD" for n in ("Georgetown", "Linden", "New Amsterdam", "Berbice"))
PEOPLE = (
	("warehouse", "Wendell", "Persaud", access.WAREHOUSE, GEO), ("linden", "Leah", "Thomas", access.WAREHOUSE, LIN), ("orders", "Omar", "Khan", access.ORDERS, None),
	("recall", "Rhea", "Singh", access.RECALL, None), ("manager", "Marva", "James", access.MANAGER, None),
	("executive", "Edwin", "Fraser", access.EXECUTIVE, None), ("admin", "Anita", "Gomes", access.ADMIN, None),
)


def load():
	password = os.environ.get("DEMO_PASSWORD")
	if not password:
		raise SystemExit("Set DEMO_PASSWORD first. ./setup.sh does this for you.")
	if frappe.db.exists("User", "manager@fdirt.example"):
		print("The demo is already loaded.")
		return
	users(password)
	stock_and_orders()
	frappe.db.commit()
	print("Demo loaded.")


def users(password):
	for login, first, last, role, place in PEOPLE:
		email = f"{login}@fdirt.example"
		frappe.get_doc({"doctype": "User", "email": email, "first_name": first, "last_name": last, "send_welcome_email": 0, "user_type": "System User"}).insert(ignore_permissions=True)
		frappe.get_doc({"doctype": "Location Assignment", "user": email, "role": role, "all_locations": int(not place), "warehouse": place}).insert(ignore_permissions=True)
		update_password(email, password, logout_all_sessions=False)


class Maker:
	count = 0

	def rid(self):
		self.count += 1
		return f"demo-{self.count}"

	def supplier(self, name, person, phone):
		return frappe.get_doc({"doctype": "Supplier", "supplier_name": name, "fdirt_contact_name": person, "fdirt_phone": phone}).insert().name

	def customer(self, name, person, phone, address):
		return frappe.get_doc({"doctype": "Customer", "customer_name": name, "fdirt_contact_name": person, "fdirt_phone": phone, "fdirt_address": address}).insert().name

	def item(self, sku, name, uom, notes, dated=1):
		return frappe.get_doc({"doctype": "Item", "item_code": sku, "item_name": name, "stock_uom": uom, "fdirt_storage_notes": notes, "fdirt_expiry_required": dated}).insert().name

	def receive(self, supplier, item, code, qty, warehouse, days_ago, expiry_days, ref, **extra):
		return services.receive_delivery(
			supplier=supplier, item=item, supplier_batch_code=code, qty=qty, uom=frappe.db.get_value("Item", item, "stock_uom"), warehouse=warehouse, delivery_reference=ref,
			received_date=add_days(today(), -days_ago), expiry_date=add_days(today(), expiry_days) if expiry_days is not None else None, request_id=self.rid(), **extra)["batch"]

	def transfer(self, batch, source, target, qty, got=None):
		t = services.send_transfer(batch=batch, from_warehouse=source, to_warehouse=target, qty=qty, request_id=self.rid())["name"]
		if got is not None:
			services.confirm_transfer(transfer=t, qty=got, request_id=self.rid())

	def order(self, customer, item, qty, warehouse, due, send=()):
		doc = frappe.get_doc({"doctype": "Sales Order", "customer": customer, "transaction_date": today(), "delivery_date": add_days(today(), due), "set_warehouse": warehouse, "items": [{"item_code": item, "qty": qty, "warehouse": warehouse}]}).insert()
		doc.submit()
		for batch, amount in send:
			orders.dispatch_order(order=doc.name, lines=json.dumps([{"line": doc.items[0].name, "batch": batch, "warehouse": warehouse, "qty": amount}]), request_id=self.rid())
		return doc.name


def stock_and_orders():
	m = Maker()
	fresh = m.supplier("Fresh Farms Ltd.", "Devi Ramdin", "600-0101")
	farm = m.supplier("Farm Fresh Supplies", "Colin Baker", "600-0102")
	valley = m.supplier("Green Valley Suppliers", "Asha Lall", "600-0103")
	coast = m.supplier("East Coast Supplies", "Troy Adams", "600-0104")
	abc = m.customer("ABC Supermarket", "Nadia Ali", "600-0201", "12 Main Street, Georgetown")
	xyz = m.customer("XYZ Store", "Paul Grant", "600-0202", "4 Water Street, Georgetown")
	city = m.customer("City Grocery", "Joy Semple", "600-0203", "88 Regent Street, Georgetown")
	market = m.customer("Market Plus", "Kevin Roy", "600-0204", "2 Strand, New Amsterdam")
	daily = m.customer("Daily Needs Store", "Mary Lewis", "600-0205", "15 Republic Avenue, Linden")
	chicken = m.item("CHK-001", "Frozen Chicken", "Unit", "Keep at -18 °C or colder")
	beans = m.item("BNS-002", "Canned Beans", "Unit", "Cool, dry shelf")
	rice = m.item("RIC-003", "Rice", "Unit", "Dry, off the floor")
	oil = m.item("OIL-004", "Cooking Oil", "Case", "Away from heat and light")
	milk = m.item("MLK-005", "Evaporated Milk", "Case", "Cool, dry shelf")
	foil = m.item("FOI-006", "Kitchen Foil", "Box", "Any dry shelf", 0)

	# Test Case 5, data set A: complete records.
	a = m.receive(fresh, chicken, "FF-2601", 200, GEO, 12, 200, "DEL-1001")
	m.transfer(a, GEO, LIN, 50, 50)
	services.hold_stock(batch=a, warehouse=LIN, hold_type="Under Investigation", reason="Freezer alarm overnight", request_id=m.rid())
	m.order(abc, chicken, 30, GEO, 1, [(a, 30)])
	m.order(xyz, chicken, 20, GEO, 1, [(a, 20)])
	# Data set B: another complete batch, on hold everywhere.
	b = m.receive(farm, beans, "00742", 160, GEO, 10, 500, "DEL-1002")
	m.transfer(b, GEO, NAM, 40, 40)
	m.order(market, beans, 25, GEO, 1, [(b, 25)])
	m.order(daily, beans, 15, GEO, 1, [(b, 15)])
	m.order(abc, beans, 30, GEO, 3)
	recall.flag_batch(batch=b, warehouse=NAM, reason="Swollen cans found on the shelf", request_id=m.rid())
	recall.add_note(batch=b, note="Supplier asked for the canning line records.")
	# Data set C: carried over from paper, so its movements are missing.
	legacy.load(rice, valley, "GV-0309", {GEO: 60, LIN: 30}, city, GEO, 15, add_days(today(), 300))
	# A short order, a transfer on the way, a transfer difference, and an adjustment to approve.
	o = m.receive(coast, oil, "EC-118", 6, GEO, 6, 400, "DEL-1003", expected_qty=8)
	m.order(daily, oil, 10, GEO, 4)
	early = m.receive(coast, milk, "EM-501", 40, GEO, 8, 21, "DEL-1004")
	m.receive(coast, milk, "EM-502", 60, GEO, 3, 260, "DEL-1005")
	m.order(xyz, milk, 25, GEO, 2, [(early, 10)])
	m.transfer(early, GEO, BER, 5)
	late = m.receive(coast, milk, "EM-503", 30, LIN, 3, 280, "DEL-1006")
	m.transfer(late, LIN, GEO, 10, 7)
	services.request_adjustment(batch=o, warehouse=GEO, qty_change=-1, reason="One case leaked", request_id=m.rid())
	# No expiry date, already expired, and a product without dates.
	m.receive(valley, rice, "GV-0410", 45, NAM, 2, None, "DEL-1007")
	m.receive(farm, beans, "00699", 12, BER, 30, -4, "DEL-1008")
	m.receive(farm, foil, "KF-20", 25, GEO, 20, None, "DEL-1009")
