"""What the screens read."""

import frappe
from frappe.utils import add_days, flt, getdate, today

from fdirt import orders, stock
from fdirt import access
from fdirt.access import ACTIONS, can, can_see_customers, hide_customers, location_name, permitted_locations, require
from fdirt.services import open_transfers


def boot(bootinfo):
	bootinfo.fdirt = context()
	# Staff see only the tracker. ERPNext's own menus stay for administrators.
	if permitted_locations() == set() or can("archive") and "System Manager" in frappe.get_roles() or frappe.session.user == "Administrator":
		return
	bootinfo.module_sidebars = {k: v for k, v in (bootinfo.get("module_sidebars") or {}).items() if k == "FDIRT"}
	if not {a.role for a in access.assignments()} & {access.MANAGER, access.ADMIN}:
		# Links that would only open on a refusal or on the person's own account.
		for sidebar in bootinfo.module_sidebars.values():
			sidebar["items"] = [i for i in sidebar["items"] if i.get("link_to") not in ("User", "Warehouse") and i.get("label") != "Administration"]
	for app in bootinfo.get("app_data") or []:
		if app.get("app_name") != "fdirt":
			app.update(dock=[], on_apps_screen=False)


@frappe.whitelist()
def context():
	places = stock.locations() if frappe.db.has_column("Warehouse", "fdirt_location") else []
	mine = permitted_locations()
	return {
		"locations": [{"value": p.name, "label": p.warehouse_name, "mine": mine is None or p.name in mine} for p in places],
		"can": {a: can(a) for a in ACTIONS},
	}


@frappe.whitelist()
def product(item):
	require("view_stock")
	return frappe.db.get_value("Item", item, ["name", "item_name", "stock_uom", "fdirt_expiry_required"], as_dict=True)


@frappe.whitelist()
def stock_board(warehouse=None, text=None):
	"""FR-024, FR-025: stock by location, product and batch."""
	require("view_stock")
	rows = stock.positions(warehouses=[warehouse] if warehouse else None)
	if text:
		q = text.strip().lower()
		rows = [r for r in rows if q in f"{r.batch} {r.code} {r.item} {r.item_name} {r.supplier_name}".lower()]
	fields = "batch code item item_name stock_uom supplier_name warehouse location on_hand held reserved available status why expiry_date best_before received in_transit".split()
	mine = permitted_locations()
	return {
		"rows": [{f: r.get(f) for f in fields} for r in rows],
		"totals": location_totals(rows),
		"transfers": [t for t in open_transfers(mine) if not warehouse or warehouse in (t.fdirt_to, t.fdirt_from)],
		"holds": [
			dict(h, location=location_name(h.warehouse))
			for h in frappe.get_all("Stock Hold", filters={"status": "Active", **({"warehouse": warehouse} if warehouse else {})}, fields=["name", "batch", "warehouse", "qty", "whole_location", "hold_type", "reason", "raised_on"], order_by="creation desc")
		],
	}


def location_totals(rows):
	"""One line for each product at each location: the sum of its batches there (FR-024)."""
	found = {}
	for r in rows:
		t = found.setdefault((r.location, r.item), frappe._dict(location=r.location, item=r.item, item_name=r.item_name, stock_uom=r.stock_uom, batches=0, on_hand=0, held=0, reserved=0, available=0))
		t.batches += 1
		for f in ("on_hand", "held", "reserved", "available"):
			t[f] = flt(t[f] + r[f], 3)
	return sorted(found.values(), key=lambda t: (t.location, t.item_name))


@frappe.whitelist()
def movement_history(batch=None, warehouse=None):
	require("view_stock")
	rows = stock.movements(batch=batch, warehouse=warehouse)
	return rows if can_see_customers() else hide_customers(rows)


@frappe.whitelist()
def dashboard():
	"""PF14, FR-080."""
	require("dashboard")
	mine = permitted_locations()
	rows = [r for r in stock.positions() if mine is None or r.warehouse in mine or r.in_transit]
	soon = add_days(getdate(today()), 30)
	scope = {} if mine is None else {"warehouse": ("in", list(mine) or [""])}
	by_location = {}
	for r in rows:
		entry = by_location.setdefault(r.location, {"location": r.location, "batches": 0, "held": 0, "available": 0})
		entry["batches"] += 1
		entry["held"] += 1 if r.held else 0
		entry["available"] += 1 if r.available else 0
	needs = orders.orders_needing_stock(mine)
	if not can_see_customers():
		hide_customers(needs)
	issues = frappe.get_all("Batch Issue", filters={"status": ("in", stock.OPEN_ISSUE)}, fields=["name", "batch", "supplier_batch_code", "item_name", "status", "hold_status", "warehouse", "reason", "raised_on"], order_by="creation desc")
	for i in issues:
		i.location = location_name(i.warehouse)
	expiring = {}
	for r in rows:
		if r.expiry_date and getdate(r.expiry_date) <= soon and r.on_hand:
			e = expiring.setdefault(r.batch, {"batch": r.batch, "code": r.code, "item_name": r.item_name, "expiry_date": r.expiry_date, "on_hand": 0, "uom": r.stock_uom, "status": r.status})
			e["on_hand"] = flt(e["on_hand"] + r.on_hand, 3)
	open_orders = frappe.get_all("Sales Order", filters={"docstatus": 1, "fdirt_status": ("in", (orders.PENDING, orders.PARTIAL))}, pluck="name")
	return {
		"issues": issues,
		"needs": needs,
		"expiring": sorted(expiring.values(), key=lambda x: str(x["expiry_date"])),
		"corrections": correction_list(),
		"adjustments": [dict(a, location=location_name(a.warehouse)) for a in frappe.get_all("Stock Adjustment", filters={"status": "Pending Approval", **scope}, fields=["name", "batch", "warehouse", "qty_change", "reason", "entered_by"], order_by="creation")],
		"discrepancies": [dict(d, location=location_name(d.to_warehouse)) for d in frappe.get_all("Transfer Discrepancy", filters={"status": "Open"}, fields=["name", "batch", "to_warehouse", "qty_missing", "qty_sent"], order_by="creation") if mine is None or d.to_warehouse in mine],
		"transfers": open_transfers(mine),
		"holds": frappe.db.count("Stock Hold", {"status": "Active", **scope}),
		"open_orders": len(open_orders),
		"locations": sorted(by_location.values(), key=lambda x: x["location"]),
		"can": {a: can(a) for a in ACTIONS},
	}


def correction_list():
	"""FR-019."""
	rows = frappe.db.sql(
		stock.BATCH_SQL + " where i.fdirt_expiry_required = 1 and b.expiry_date is null order by b.creation", as_dict=True
	)
	return [{"batch": r.name, "code": r.code, "item_name": r.item_name, "supplier_name": r.supplier_name, "received": r.received} for r in rows]


@frappe.whitelist()
def order_view(order):
	"""Extra facts shown on a confirmed order."""
	doc = frappe.get_doc("Sales Order", order)
	doc.check_permission("read")
	reservations = orders.open_reservations(order)
	info = stock.batches_info({r.batch for r in reservations})
	names = {r.name: r.item_name for r in doc.items}
	for r in reservations:
		block = stock.batch_block(info[r.batch])
		r.update(item_name=names.get(r.line), location=location_name(r.warehouse), code=info[r.batch].code, status=block[0] if block else stock.AVAILABLE, expiry_date=info[r.batch].expiry_date)
	history = frappe.db.sql(
		"""select d.name as dispatch, d.posting_date, d.is_return, i.name as line, i.item_name, i.batch_no as batch, i.warehouse, i.qty, i.stock_uom as uom, d.owner
		from `tabDelivery Note` d join `tabDelivery Note Item` i on i.parent = d.name
		where d.docstatus = 1 and i.against_sales_order = %s order by d.creation, i.idx""", order, as_dict=True)
	users = stock.user_names({h.owner for h in history})
	for h in history:
		h.update(location=location_name(h.warehouse), user_name=users.get(h.owner, h.owner))
	places = {row.warehouse for row in doc.items}
	return {
		"reservations": reservations, "dispatches": history,
		"lines": [{"name": r.name, "item_name": r.item_name, "location": location_name(r.warehouse), "uom": r.stock_uom, "ordered": r.qty, "reserved": r.fdirt_reserved, "unallocated": r.fdirt_unallocated, "dispatched": r.fdirt_dispatched, "outstanding": r.fdirt_outstanding} for r in doc.items],
		"can_dispatch": all(can("dispatch", w) for w in places), "can_order": all(can("order", w) for w in places), "can_return": can("return"),
	}
