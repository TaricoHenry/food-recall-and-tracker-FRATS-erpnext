"""The data behind each list report. ERPNext exports them as CSV or Excel (FR-083, FR-084)."""

import frappe
from frappe import _
from frappe.utils import add_days, format_datetime, getdate, now_datetime, today

from fdirt import api, orders, stock
from fdirt.access import location_name, permitted_locations, require


def col(label, fieldname, fieldtype="Data", width=130, options=None):
	return {"label": label, "align": "right" if fieldtype == "Float" else "left", "fieldname": fieldname, "fieldtype": fieldtype, "width": width, "options": options}


def num(label, fieldname, width=105):
	return {**col(label, fieldname, "Float", width), "precision": 3}


BATCH = col("Batch", "batch", "Link", 130, "Batch")
CODE = col("Supplier batch code", "code", width=150)
PRODUCT = col("Product", "item_name", width=180)
SKU = col("SKU", "item", width=110)
PLACE = col("Location", "location", width=130)
UNIT = col("Unit", "stock_uom", width=70)


def made(filters):
	"""FR-085: who made the report, when, and what they asked for."""
	names = {"warehouse": location_name}
	asked = "; ".join(f"{frappe.unscrub(k)}: {names.get(k, str)(v)}" for k, v in (filters or {}).items() if v) or _("everything")
	who = frappe.db.get_value("User", frappe.session.user, "full_name")
	return frappe.utils.escape_html(_("Made by {0} on {1}. Showing: {2}.").format(who, format_datetime(now_datetime(), "d MMM yyyy, HH:mm"), asked))


def stock_by_location(filters=None):
	require("view_stock")
	f = filters or {}
	rows = stock.positions(items=[f["item"]] if f.get("item") else None, warehouses=[f["warehouse"]] if f.get("warehouse") else None)
	if f.get("status"):
		rows = [r for r in rows if r.status == f["status"]]
	columns = [PLACE, SKU, PRODUCT, BATCH, CODE, col("Supplier", "supplier_name", width=150), col("Status", "status"), col("Expiry date", "expiry_date", "Date", 105), col("Best before", "best_before", "Date", 105), num("On hand", "on_hand"), num("Held", "held"), num("Reserved", "reserved"), num("Available", "available"), UNIT, col("Why it is blocked", "why", width=260)]
	return columns, rows, made(f)


def batch_movements(filters=None):
	require("view_stock")
	f = filters or {}
	rows = stock.movements(batch=f.get("batch"), warehouse=f.get("warehouse"), item=f.get("item"), since=f.get("from_date"), until=f.get("to_date"))
	hide = not frappe.has_permission("Customer", "read")
	names = dict(frappe.get_all("Item", fields=["name", "item_name"], as_list=True))
	for r in rows:
		r.item_name = names.get(r.item)
		if hide and r.kind == "Dispatch":
			r.destination = _("Customer")
		elif hide and r.kind == "Customer Return":
			r.origin = _("Customer")
	columns = [col("Date", "happened_on", "Datetime", 160), col("Movement", "kind", width=140), BATCH, PRODUCT, num("Quantity", "qty"), col("From", "origin", width=170), col("To", "destination", width=170), col("Record", "voucher_no"), col("Reference", "reference", width=140), col("Recorded by", "user_name", width=150)]
	return columns, rows, made(f)


def order_status(filters=None):
	f = filters or {}
	where, args = "", {}
	for key, sql in (("status", "so.fdirt_status = %(status)s"), ("customer", "so.customer = %(customer)s"), ("warehouse", "i.warehouse = %(warehouse)s"), ("from_date", "so.delivery_date >= %(from_date)s"), ("to_date", "so.delivery_date <= %(to_date)s")):
		if f.get(key):
			where += f" and {sql}"
			args[key] = f[key]
	where += _my_places("i.warehouse", args)
	rows = frappe.db.sql(
		f"""select so.name as `order`, so.customer_name as customer, so.fdirt_status as status, so.transaction_date as ordered_on, so.delivery_date as due,
			i.item_code as item, i.item_name, i.warehouse, i.qty as ordered, i.fdirt_reserved as reserved, i.fdirt_unallocated as unallocated,
			i.fdirt_dispatched as dispatched, i.fdirt_outstanding as outstanding, i.stock_uom
		from `tabSales Order` so join `tabSales Order Item` i on i.parent = so.name where 1 = 1 {where} order by so.delivery_date, so.name, i.idx""", args, as_dict=True)
	for r in rows:
		r.location = location_name(r.warehouse)
	columns = [col("Order", "order", "Link", 110, "Sales Order"), col("Customer", "customer", width=180), col("Status", "status", width=150), col("Order date", "ordered_on", "Date", 105), col("Due", "due", "Date", 105), PRODUCT, PLACE, num("Ordered", "ordered"), num("Reserved", "reserved"), num("Unallocated", "unallocated"), num("Dispatched", "dispatched"), num("Outstanding", "outstanding"), UNIT]
	return columns, rows, made(f)


def dispatch_history(filters=None):
	f = filters or {}
	where, args = "", {}
	for key, sql in (("customer", "d.customer = %(customer)s"), ("batch", "i.batch_no = %(batch)s"), ("warehouse", "i.warehouse = %(warehouse)s"), ("from_date", "d.posting_date >= %(from_date)s"), ("to_date", "d.posting_date <= %(to_date)s")):
		if f.get(key):
			where += f" and {sql}"
			args[key] = f[key]
	where += _my_places("i.warehouse", args)
	rows = frappe.db.sql(
		f"""select d.name as dispatch, d.posting_date as sent_on, if(d.is_return, 'Return', 'Dispatch') as kind, d.customer_name as customer,
			i.against_sales_order as `order`, i.item_name, i.batch_no as batch, b.fdirt_supplier_batch_code as code, i.warehouse, i.qty, i.stock_uom, d.owner
		from `tabDelivery Note` d join `tabDelivery Note Item` i on i.parent = d.name left join `tabBatch` b on b.name = i.batch_no
		where d.docstatus = 1 {where} order by d.posting_date, d.creation, i.idx""", args, as_dict=True)
	users = stock.user_names({r.owner for r in rows})
	for r in rows:
		r.update(location=location_name(r.warehouse), user_name=users.get(r.owner, r.owner))
	columns = [col("Record", "dispatch", "Link", 110, "Delivery Note"), col("Date", "sent_on", "Date", 105), col("Type", "kind", width=90), col("Customer", "customer", width=180), col("Order", "order", "Link", 110, "Sales Order"), PRODUCT, BATCH, CODE, PLACE, num("Quantity", "qty"), UNIT, col("Recorded by", "user_name", width=150)]
	return columns, rows, made(f)


def _my_places(column, args):
	mine = permitted_locations()
	if mine is None:
		return ""
	args["mine"] = list(mine) or [""]
	return f" and {column} in %(mine)s"


def reallocation(filters=None):
	"""FR-063, FR-080."""
	require("dashboard")
	columns = [col("Order", "order", "Link", 110, "Sales Order"), col("Customer", "customer", width=180), col("Due", "delivery_date", "Date", 105), PRODUCT, PLACE, num("Outstanding", "outstanding"), num("Secured", "secured"), num("Short", "short"), col("Unit", "uom", width=70), col("Why", "reason", width=260)]
	return columns, orders.orders_needing_stock(permitted_locations()), made(filters)


def expiry(filters=None):
	"""Batches that expired, will soon, or have no date (FR-019)."""
	require("view_stock")
	f = filters or {}
	until = add_days(getdate(today()), int(f.get("days") or 30))
	rows = [r for r in stock.positions(warehouses=[f["warehouse"]] if f.get("warehouse") else None) if r.expiry_date and getdate(r.expiry_date) <= until or r.best_before and getdate(r.best_before) <= until]
	for r in rows:
		r.note = r.why or _("Dates pass soon")
	for c in api.correction_list():
		rows.append(frappe._dict(c, stock_uom="", location="", status="On Hold", note=_("Expiry date missing")))
	columns = [BATCH, CODE, PRODUCT, col("Supplier", "supplier_name", width=150), PLACE, col("Expiry date", "expiry_date", "Date", 105), col("Best before", "best_before", "Date", 105), col("Status", "status"), num("On hand", "on_hand"), UNIT, col("Note", "note", width=260)]
	return columns, rows, made(f)


def adjustments(filters=None):
	"""FR-030: every value the requirement names."""
	f = filters or {}
	mine = permitted_locations()
	where = {k: v for k, v in (("status", f.get("status")), ("warehouse", f.get("warehouse"))) if v}
	if mine is not None:
		where["warehouse"] = ("in", [w for w in mine if not f.get("warehouse") or w == f["warehouse"]] or [""])
	rows = frappe.get_all("Stock Adjustment", filters=where, fields=["name", "batch", "warehouse", "qty_change", "reason", "adjustment_date", "status", "entered_by", "approved_by", "approved_on", "decision_note"], order_by="creation desc")
	users = stock.user_names({u for r in rows for u in (r.entered_by, r.approved_by)})
	for r in rows:
		r.update(location=location_name(r.warehouse), entered=users.get(r.entered_by), decided=users.get(r.approved_by))
	columns = [col("Adjustment", "name", "Link", 130, "Stock Adjustment"), BATCH, PLACE, num("Change", "qty_change"), col("Reason", "reason", width=220), col("Date", "adjustment_date", "Date", 105), col("Status", "status", width=140), col("Entered by", "entered", width=150), col("Decided by", "decided", width=150), col("Decided on", "approved_on", "Datetime", 160), col("Note", "decision_note", width=200)]
	return columns, rows, made(f)
