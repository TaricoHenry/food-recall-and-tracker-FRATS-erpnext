"""The data behind each list report. ERPNext exports them as CSV or Excel (FR-083, FR-084)."""

import frappe
from frappe import _
from frappe.utils import add_days, cint, cstr, flt, format_datetime, getdate, now_datetime, today

from fdirt import api, audit, orders, stock
from fdirt.access import can_see_customers, hide_customers, location_name, permitted_locations, require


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


def facts(filters):
	"""FR-085: who made the report, when, and what they asked for."""
	names = {"warehouse": location_name}
	asked = "; ".join(f"{frappe.unscrub(k)}: {names.get(k, str)(v)}" for k, v in (filters or {}).items() if v) or _("everything")
	who = frappe.db.get_value("User", frappe.session.user, "full_name")
	return frappe._dict(who=who, when=format_datetime(now_datetime(), "d MMM yyyy, HH:mm"), asked=asked)


def made(filters):
	f = facts(filters)
	return frappe.utils.escape_html(_("Made by {0} on {1}. Showing: {2}.").format(f.who, f.when, f.asked))


def _ours(name):
	return frappe.db.get_value("Report", name, "module") == "FDIRT"


def _remember(action, name, filters):
	filters = frappe.parse_json(filters or "{}") or {}
	doc = frappe._dict(doctype="Report", name=name, warehouse=filters.get("warehouse"))
	audit.log(action, doc, summary=_("Showing: {0}").format(facts(filters).asked))
	frappe.local.flags.commit = True  # opening a report is a GET, which is not saved by default


@frappe.whitelist()
def run(report_name, filters=None, **kwargs):
	"""ERPNext's report screen, plus a line in the history for each report made."""
	from frappe.desk import query_report

	kwargs = {k: v for k, v in kwargs.items() if k in ("ignore_prepared_report", "custom_columns", "is_tree", "parent_field", "are_default_filters", "js_filters")}
	result = query_report.run(report_name, filters, **kwargs)
	if _ours(report_name):
		_remember("Report made", report_name, filters)
	return result


@frappe.whitelist(methods=["POST"])
def export_query():
	"""ERPNext's CSV and Excel export, with FR-085's facts above the rows and a plain message if it fails (FR-087)."""
	from frappe.desk import query_report

	form = frappe.local.form_dict
	name = form.get("report_name")
	if not _ours(name):
		return query_report.export_query()
	filters = frappe.parse_json(form.get("filters") or "{}") or {}
	f = facts(filters)
	form.include_filters = 1
	form.export_in_background = 0  # that way sends the file by email, which isn't set up
	form.applied_filters = frappe.as_json({_("Report"): name, _("Made by"): f.who, _("Made on"): f.when, _("Showing"): f.asked})
	frappe.permissions.can_export(frappe.get_cached_value("Report", name, "ref_doctype"), raise_exception=True)
	try:
		query_report.export_query()
		if not frappe.response.get("filecontent"):
			raise ValueError("The file is empty")
	except frappe.PermissionError:
		raise
	except Exception:
		for key in ("filecontent", "filename", "type"):
			frappe.response.pop(key, None)
		frappe.log_error(title=f"Export of {name} failed")
		frappe.throw(_("{0} could not be exported, so no file was saved. Please try again.").format(name), title=_("Export failed"))
	frappe.response.filename = f"{name} {today()}.{frappe.response.filename.rsplit('.', 1)[-1]}"
	_remember("Exported", name, filters)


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
	if not can_see_customers():
		hide_customers(rows)
	names = dict(frappe.get_all("Item", fields=["name", "item_name"], as_list=True))
	for r in rows:
		r.item_name = names.get(r.item)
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
	rows = orders.orders_needing_stock(permitted_locations())
	return columns, rows if can_see_customers() else hide_customers(rows), made(filters)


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
	where = {k: v for k, v in (("status", f.get("status")), ("warehouse", f.get("warehouse")), ("batch", f.get("batch"))) if v}
	if mine is not None:
		where["warehouse"] = ("in", [w for w in mine if not f.get("warehouse") or w == f["warehouse"]] or [""])
	rows = frappe.get_all("Stock Adjustment", filters=where, fields=["name", "batch", "warehouse", "qty_change", "reason", "adjustment_date", "status", "entered_by", "approved_by", "approved_on", "decision_note"], order_by="creation desc")
	users = stock.user_names({u for r in rows for u in (r.entered_by, r.approved_by)})
	for r in rows:
		r.update(location=location_name(r.warehouse), entered=users.get(r.entered_by), decided=users.get(r.approved_by))
	columns = [col("Adjustment", "name", "Link", 130, "Stock Adjustment"), BATCH, PLACE, num("Change", "qty_change"), col("Reason", "reason", width=220), col("Date", "adjustment_date", "Date", 105), col("Status", "status", width=140), col("Entered by", "entered", width=150), col("Decided by", "decided", width=150), col("Decided on", "approved_on", "Datetime", 160), col("Note", "decision_note", width=200)]
	return columns, rows, made(f)


def products_and_suppliers(filters=None):
	"""SF-01: every product with the suppliers it has come from, then suppliers with no delivery yet."""
	require("view_stock")
	f = filters or {}
	on_hand = {}
	for (batch, _place), qty in stock.on_hand().items():
		on_hand[batch] = on_hand.get(batch, 0) + qty
	pairs = {}
	for b in frappe.get_all("Batch", fields=["name", "item", "supplier"]):
		p = pairs.setdefault((b.item, b.supplier), [0, 0.0])
		p[0] += 1
		p[1] = flt(p[1] + on_hand.get(b.name, 0), 3)
	suppliers = {s.name: s for s in frappe.get_all("Supplier", fields=["name", "supplier_name", "disabled"], order_by="supplier_name")}
	say = lambda off: _("Inactive") if off else _("Active")
	rows = []
	for i in frappe.get_all("Item", fields=["name", "item_name", "stock_uom", "fdirt_expiry_required", "fdirt_storage_notes", "disabled"], order_by="item_name"):
		for sup in sorted((s for it, s in pairs if it == i.name), key=cstr) or [None]:
			s = suppliers.get(sup)
			n, qty = pairs.get((i.name, sup), (0, 0))
			rows.append(frappe._dict(item=i.name, item_name=i.item_name, stock_uom=i.stock_uom, dated=_("Yes") if i.fdirt_expiry_required else _("No"), notes=i.fdirt_storage_notes, product_status=say(i.disabled), supplier=sup, supplier_name=s.supplier_name if s else "", supplier_status=say(s.disabled) if s else "", batches=n, on_hand=qty))
	used = {s for _i, s in pairs}
	rows += [frappe._dict(supplier=s.name, supplier_name=s.supplier_name, supplier_status=say(s.disabled), batches=0, on_hand=0) for s in suppliers.values() if s.name not in used]
	if f.get("status"):
		rows = [r for r in rows if f["status"] in (r.product_status, r.supplier_status)]
	columns = [SKU, PRODUCT, UNIT, col("Expiry date required", "dated", width=150), col("Storage notes", "notes", width=200), col("Product status", "product_status", width=125), col("Supplier ID", "supplier", "Link", 110, "Supplier"), col("Supplier", "supplier_name", width=170), col("Supplier status", "supplier_status", width=125), num("Batches", "batches", 90), num("On hand", "on_hand")]
	return columns, rows, made(f)


def deliveries_received(filters=None):
	"""SF-02: every receipt, with what was expected against what came (FR-013, FR-014, FR-020)."""
	require("view_stock")
	f = filters or {}
	where, args = "", {}
	for key, sql in (("supplier", "pr.supplier = %(supplier)s"), ("warehouse", "i.warehouse = %(warehouse)s"), ("from_date", "pr.posting_date >= %(from_date)s"), ("to_date", "pr.posting_date <= %(to_date)s")):
		if f.get(key):
			where += f" and {sql}"
			args[key] = f[key]
	if cint(f.get("only_differences")):
		where += " and pr.fdirt_difference != 0"
	rows = frappe.db.sql(
		f"""select pr.name as receipt, pr.posting_date as received, s.supplier_name, i.item_code as item, i.item_name, i.batch_no as batch, b.fdirt_supplier_batch_code as code,
			i.warehouse, i.qty, i.stock_uom, nullif(pr.fdirt_expected_qty, 0) as expected, pr.fdirt_difference as difference, pr.supplier_delivery_note as reference, b.expiry_date, b.fdirt_best_before as best_before, pr.owner
		from `tabPurchase Receipt` pr join `tabPurchase Receipt Item` i on i.parent = pr.name left join `tabBatch` b on b.name = i.batch_no left join `tabSupplier` s on s.name = pr.supplier
		where pr.docstatus = 1 {where} order by pr.posting_date, pr.creation""", args, as_dict=True)
	users = stock.user_names({r.owner for r in rows})
	for r in rows:
		r.update(location=location_name(r.warehouse), user_name=users.get(r.owner, r.owner))
	columns = [col("Receipt", "receipt", "Link", 110, "Purchase Receipt"), col("Received", "received", "Date", 105), col("Supplier", "supplier_name", width=160), PRODUCT, BATCH, CODE, PLACE, num("Received", "qty"), num("Expected", "expected"), num("Short", "difference"), UNIT, col("Delivery reference", "reference", width=150), col("Expiry date", "expiry_date", "Date", 105), col("Best before", "best_before", "Date", 105), col("Recorded by", "user_name", width=150)]
	return columns, rows, made(f)


def recall_history(filters=None):
	"""SF-06: every flag, decision and reversal (FR-068, FR-071)."""
	require("view_stock")
	f = filters or {}
	where = {"status": f["status"]} if f.get("status") else {}
	rows = frappe.get_all("Batch Issue", filters=where, fields=["name", "batch", "supplier_batch_code as code", "item_name", "supplier", "status", "hold_status", "warehouse", "reason", "raised_by", "raised_on", "decision", "decision_reason", "evidence", "decided_by", "decided_on"], order_by="raised_on")
	if f.get("from_date"):
		rows = [r for r in rows if getdate(r.raised_on) >= getdate(f["from_date"])]
	if f.get("to_date"):
		rows = [r for r in rows if getdate(r.raised_on) <= getdate(f["to_date"])]
	back = {r.batch_issue: r for r in frappe.get_all("Recall Reversal", fields=["batch_issue", "reversed_by", "reversed_on", "reason"])}
	users = stock.user_names({u for r in rows for u in (r.raised_by, r.decided_by)} | {r.reversed_by for r in back.values()})
	for r in rows:
		b = back.get(r.name)
		r.update(location=location_name(r.warehouse), raised=users.get(r.raised_by), decided=users.get(r.decided_by), reversal=f"{users.get(b.reversed_by)}: {b.reason}" if b else "", reversed_on=b.reversed_on if b else None)
	columns = [col("Issue", "name", "Link", 120, "Batch Issue"), BATCH, CODE, PRODUCT, col("Status", "status", width=140), col("Hold", "hold_status", width=140), PLACE, col("Reason", "reason", width=220), col("Flagged by", "raised", width=140), col("Flagged on", "raised_on", "Datetime", 160), col("Decision", "decision", width=130), col("Decision reason", "decision_reason", width=200), col("Evidence", "evidence", width=180), col("Decided by", "decided", width=140), col("Decided on", "decided_on", "Datetime", 160), col("Reversed", "reversal", width=200), col("Reversed on", "reversed_on", "Datetime", 160)]
	return columns, rows, made(f)


def system_history(filters=None):
	"""SF-09: who changed what, for the locations this manager looks after (FR-094, FR-095)."""
	f = filters or {}
	where = [["happened_on", ">=", f.get("from_date") or add_days(today(), -30)]]
	if f.get("to_date"):
		where.append(["happened_on", "<", add_days(f["to_date"], 1)])
	where += [[field, "=", f[key]] for key, field in (("user", "user"), ("record_type", "reference_doctype"), ("record", "reference_name"), ("warehouse", "warehouse")) if f.get(key)]
	rows = frappe.get_list("Audit Entry", filters=where, fields=["name", "happened_on", "user", "action", "reference_doctype", "reference_name", "warehouse", "summary", "changes"], order_by="happened_on desc, creation desc", limit_page_length=0)
	users = stock.user_names({r.user for r in rows})
	for r in rows:
		r.update(who=users.get(r.user, r.user), location=location_name(r.warehouse) if r.warehouse else "", changed="; ".join(_("{0}: {1} to {2}").format(c[0], c[1] or _("empty"), c[2] or _("empty")) for c in frappe.parse_json(r.changes or "[]")))
	columns = [col("When", "happened_on", "Datetime", 160), col("Who", "who", width=150), col("Action", "action", width=110), col("Record type", "reference_doctype", width=140), col("Record", "reference_name", width=140), PLACE, col("What changed", "changed", width=340), col("Summary", "summary", width=300)]
	return columns, rows, made(f)


def refused_requests(filters=None):
	"""NFR-SEC3: every denied request."""
	f = filters or {}
	where = [["happened_on", ">=", f.get("from_date") or add_days(today(), -30)]]
	if f.get("to_date"):
		where.append(["happened_on", "<", add_days(f["to_date"], 1)])
	if f.get("user"):
		where.append(["user", "=", f["user"]])
	rows = frappe.get_list("Denied Request", filters=where, fields=["happened_on", "user", "action", "message", "address"], order_by="happened_on desc, creation desc", limit_page_length=0)
	columns = [col("When", "happened_on", "Datetime", 160), col("User", "user", width=200), col("Attempted", "action", width=170), col("Why it was refused", "message", width=420), col("Address", "address", width=260)]
	return columns, rows, made(f)
