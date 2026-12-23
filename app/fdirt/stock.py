"""Reads stock. Every quantity here is added up from ERPNext's stock ledger (FR-038)."""

import hashlib
from collections import defaultdict

import frappe
from frappe import _
from frappe.utils import cstr, flt, formatdate, getdate, today

from fdirt.access import location_name

FAR = getdate("9999-12-31")
OPEN_ISSUE = ("Suspected", "Pending Attention", "Confirmed Recall")
AVAILABLE = "Available"
LOCK_WAIT = 20


# ------------------------------------------------------------------ locking
def lock():
	"""Let one person at a time change stock, orders and holds.

	Always take this before saving anything. One lock per product looks faster but froze
	under load: a request holding a product waited for a record number held by a request
	that was waiting for the product, and the database can't see that kind of circle.
	Changes take about a tenth of a second, so taking turns is fast enough.

	The lock is held until the transaction ends. The database runs in READ COMMITTED
	mode, so after waiting we see what the previous person just saved.
	"""
	if getattr(frappe.local, "fdirt_locked", False):
		return
	if not frappe.db.sql("select get_lock(%s, %s)", (_lock_key(), LOCK_WAIT))[0][0]:
		frappe.throw(_("The system is busy with another stock change. Nothing was saved. Please try again."))
	frappe.local.fdirt_locked = True
	frappe.db.after_commit.add(unlock)
	frappe.db.after_rollback.add(unlock)


def _lock_key():
	return "fdirt:" + hashlib.sha1(frappe.local.site.encode()).hexdigest()


def unlock():
	if getattr(frappe.local, "fdirt_locked", False):
		frappe.db.sql("select release_lock(%s)", _lock_key())
		frappe.local.fdirt_locked = False


# ------------------------------------------------------------------ quantities
def _in(column, values):
	return f" and {column} in %({column.replace('.', '_')})s" if values else ""


def on_hand(batches=None, items=None, warehouses=None):
	"""{(batch, warehouse): quantity} from the movements."""
	rows = frappe.db.sql(
		f"""
		select sbe.batch_no, sle.warehouse, sum(sbe.qty) as qty
		from `tabStock Ledger Entry` sle
		join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
		where sle.is_cancelled = 0 and sle.docstatus = 1
		{_in("sbe.batch_no", batches)} {_in("sle.item_code", items)} {_in("sle.warehouse", warehouses)}
		group by sbe.batch_no, sle.warehouse
		""",
		{"sbe_batch_no": batches, "sle_item_code": items, "sle_warehouse": warehouses},
		as_dict=True,
	)
	return {(r.batch_no, r.warehouse): flt(r.qty, 6) for r in rows}


def reserved(batches=None, items=None, warehouses=None, exclude_order=None):
	"""{(batch, warehouse): quantity promised to confirmed orders and not yet dispatched}"""
	rows = frappe.db.sql(
		f"""
		select sbe.batch_no, sre.warehouse, sum(sbe.qty - sbe.delivered_qty) as qty
		from `tabStock Reservation Entry` sre
		join `tabSerial and Batch Entry` sbe
			on sbe.parent = sre.name and sbe.parenttype = 'Stock Reservation Entry'
		where sre.docstatus = 1 and sre.status not in ('Delivered', 'Cancelled', 'Closed')
		{_in("sbe.batch_no", batches)} {_in("sre.item_code", items)} {_in("sre.warehouse", warehouses)}
		{"and sre.voucher_no != %(exclude_order)s" if exclude_order else ""}
		group by sbe.batch_no, sre.warehouse
		""",
		{
			"sbe_batch_no": batches,
			"sre_item_code": items,
			"sre_warehouse": warehouses,
			"exclude_order": exclude_order,
		},
		as_dict=True,
	)
	return {(r.batch_no, r.warehouse): flt(r.qty, 6) for r in rows}


def holds(batches=None, items=None, warehouses=None):
	"""{(batch, warehouse): {qty, whole, types}} for active Stock Holds."""
	filters = {"status": "Active"}
	if batches:
		filters["batch"] = ("in", batches)
	if items:
		filters["item"] = ("in", items)
	if warehouses:
		filters["warehouse"] = ("in", warehouses)
	found = defaultdict(lambda: frappe._dict(qty=0.0, whole=False, types=set()))
	for r in frappe.get_all(
		"Stock Hold", filters=filters, fields=["batch", "warehouse", "qty", "whole_location", "hold_type"]
	):
		entry = found[(r.batch, r.warehouse)]
		entry.types.add(r.hold_type)
		if r.whole_location:
			entry.whole = True
		else:
			entry.qty += flt(r.qty)
	return found


BATCH_SQL = """
	select b.name, b.item, i.item_name, i.stock_uom, b.supplier, s.supplier_name,
		b.fdirt_supplier_batch_code as code, b.expiry_date, b.fdirt_best_before as best_before,
		b.fdirt_first_received as received, i.fdirt_expiry_required as expiry_required, b.creation,
		(select bi.status from `tabBatch Issue` bi
			where bi.batch = b.name and bi.status in ('Suspected', 'Pending Attention', 'Confirmed Recall')
			order by bi.creation desc limit 1) as issue_status,
		(select bi.name from `tabBatch Issue` bi
			where bi.batch = b.name and bi.status in ('Suspected', 'Pending Attention', 'Confirmed Recall')
			order by bi.creation desc limit 1) as issue
	from `tabBatch` b
	join `tabItem` i on i.name = b.item
	left join `tabSupplier` s on s.name = b.supplier
"""


def batches_info(names):
	if not names:
		return {}
	rows = frappe.db.sql(BATCH_SQL + " where b.name in %s", (list(names),), as_dict=True)
	return {r.name: r for r in rows}


def batch_info(name):
	info = batches_info([name]).get(name) if name else None
	if not info:
		frappe.throw(_("No batch was found for {0}.").format(name or _("an empty batch")), frappe.DoesNotExistError)
	return info


# ------------------------------------------------------------------ status
def batch_block(b, on=None):
	"""Why this batch may not go to a customer, wherever it is: (status, explanation) or None."""
	on = getdate(on or today())
	if b.issue_status == "Confirmed Recall" or (b.issue_status == "Pending Attention"):
		status = "Recalled" if b.issue_status == "Confirmed Recall" else "On Hold"
		return status, _("it is {0} under {1}").format(status.lower(), b.issue)
	if b.issue_status:
		return "On Hold", _("it is on hold under {0}").format(b.issue)
	if b.expiry_required and not b.expiry_date:
		return "On Hold", _("it is on hold because its expiry date is missing")
	if b.expiry_date and getdate(b.expiry_date) < on:
		return "Expired", _("it passed its expiry date on {0}").format(formatdate(b.expiry_date))
	if b.best_before and getdate(b.best_before) < on:
		return "Past Best Before", _("it passed its best-before date on {0}").format(formatdate(b.best_before))
	return None


def is_safety_held(b):
	return bool(b.issue_status) or bool(b.expiry_required and not b.expiry_date)


def positions(batches=None, items=None, warehouses=None, exclude_order=None, include_empty=False, on=None):
	"""One row for each batch at each location, with what is there and what can be sold."""
	batches, items, warehouses = (list(v) if v else None for v in (batches, items, warehouses))
	stock = on_hand(batches, items, warehouses)
	booked = reserved(batches, items, warehouses, exclude_order)
	held = holds(batches, items, warehouses)
	info = batches_info({b for b, _w in stock})
	transit = transit_warehouses()
	rows = []
	for (batch, warehouse), qty in stock.items():
		b = info.get(batch)
		if not b or (not qty and not include_empty):
			continue
		hold = held.get((batch, warehouse))
		block = batch_block(b, on)
		in_transit = warehouse in transit
		if block:
			status, why, held_qty = block[0], block[1], qty
		elif hold and hold.whole:
			status = "On Hold"
			why = _("it is held at this location ({0})").format(", ".join(sorted(hold.types)))
			held_qty = qty
		else:
			held_qty = min(flt(hold.qty) if hold else 0.0, qty)
			status = AVAILABLE if held_qty < qty or not qty else "On Hold"
			why = _("{0} is held at this location ({1})").format(fmt(held_qty), ", ".join(sorted(hold.types))) if hold else ""
		if in_transit and status == AVAILABLE:
			status, why = "In Transit", _("it is still being transported")
		booked_qty = flt(booked.get((batch, warehouse)))
		rows.append(
			frappe._dict(
				b,
				batch=batch,
				warehouse=warehouse,
				location=location_name(warehouse),
				on_hand=qty,
				held=flt(held_qty, 6),
				reserved=booked_qty,
				available=0.0 if in_transit else max(0.0, flt(qty - held_qty - booked_qty, 6)),
				status=status,
				why=why,
				in_transit=in_transit,
			)
		)
	rows.sort(key=lambda r: (cstr(r.item_name), pick_order(r), r.location))
	return rows


def position(batch, warehouse, exclude_order=None):
	rows = positions([batch], None, [warehouse], exclude_order, include_empty=True)
	if rows:
		return rows[0]
	b = batch_info(batch)
	return frappe._dict(
		b, batch=batch, warehouse=warehouse, location=location_name(warehouse), on_hand=0.0, held=0.0,
		reserved=0.0, available=0.0, status=(batch_block(b) or (AVAILABLE,))[0], why="", in_transit=False,
	)


def pick_order(r):
	"""Earliest expiry first; first in, first out for products without an expiry date (FR-059, FR-060)."""
	expiry = getdate(r.expiry_date) if r.expiry_required and r.expiry_date else FAR
	return (expiry, getdate(r.received) if r.received else FAR, cstr(r.creation))


def eligible(item, warehouse, exclude_order=None):
	rows = positions(None, [item], [warehouse], exclude_order)
	return sorted((r for r in rows if r.status == AVAILABLE and r.available > 0), key=pick_order)


# ------------------------------------------------------------------ locations
def company():
	return frappe.db.get_single_value("Global Defaults", "default_company") or frappe.db.get_value("Company", {})


def transit_warehouses():
	return set(frappe.get_all("Warehouse", filters={"warehouse_type": "Transit"}, pluck="name"))


def transit_warehouse():
	name = frappe.db.get_value("Warehouse", {"warehouse_type": "Transit", "company": company(), "is_group": 0})
	if not name:
		frappe.throw(_("No in-transit location is set up."))
	return name


def locations(include_disabled=False):
	filters = {"is_group": 0, "company": company(), "fdirt_location": 1}
	if not include_disabled:
		filters["disabled"] = 0
	return frappe.get_all("Warehouse", filters=filters, fields=["name", "warehouse_name"], order_by="warehouse_name")


def fmt(qty):
	return f"{flt(qty, 3):g}" if abs(flt(qty)) < 1e6 else f"{flt(qty, 3):.10g}"


# ------------------------------------------------------------------ movement history
def movements(batch=None, warehouse=None, since=None, until=None, item=None, limit=None):
	"""Every recorded movement, oldest first. Both halves of a transfer leg become one line (FR-037, FR-041)."""
	where, args = "", {"batch": batch, "wh": warehouse, "since": since, "until": until, "item": item}
	if batch:
		where += " and sbe.batch_no = %(batch)s"
	if item:
		where += " and sle.item_code = %(item)s"
	if since:
		where += " and sle.posting_date >= %(since)s"
	if until:
		where += " and sle.posting_date <= %(until)s"
	rows = frappe.db.sql(
		f"""
		select sbe.batch_no as batch, sbe.qty, sle.item_code as item, sle.warehouse, sle.voucher_type,
			sle.voucher_no, sle.voucher_detail_no as detail, sle.posting_datetime as happened_on,
			sle.creation, sle.owner as user
		from `tabStock Ledger Entry` sle
		join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
		where sle.is_cancelled = 0 and sle.docstatus = 1 {where}
		order by sle.posting_datetime, sle.creation, sle.name
		""",
		args,
		as_dict=True,
	)
	vouchers = _vouchers(rows)
	lines, seen = [], {}
	for r in rows:
		v = vouchers.get((r.voucher_type, r.voucher_no))
		if not v:
			continue  # a balance with no movement record; see unexplained()
		key = (r.voucher_no, r.detail, r.batch)
		line = seen.get(key)
		if not line:
			line = seen[key] = frappe._dict(
				batch=r.batch, item=r.item, happened_on=r.happened_on, creation=r.creation, qty=abs(flt(r.qty)),
				kind=v.kind, voucher_type=r.voucher_type, voucher_no=r.voucher_no, user=r.user,
				origin=v.origin, destination=v.destination, reference=v.reference, warehouses=set(), change=0.0,
			)
			lines.append(line)
		line.warehouses.add(r.warehouse)
		if warehouse and r.warehouse == warehouse:
			line.change += flt(r.qty)
		if v.kind == "Adjustment":
			line.qty = flt(r.qty)
		if flt(r.qty) < 0 and not line.origin:
			line.origin = location_name(r.warehouse)
		elif flt(r.qty) > 0 and not line.destination:
			line.destination = location_name(r.warehouse)
	if warehouse:
		lines = [x for x in lines if warehouse in x.warehouses]
	users = user_names({x.user for x in lines})
	for x in lines:
		x.user_name = users.get(x.user, x.user)
		x.warehouses = sorted(x.warehouses)
	return lines[-limit:] if limit else lines


def unexplained(batch):
	"""Ledger balances whose source document does not exist (FR-086)."""
	rows = frappe.db.sql(
		"""select distinct sle.voucher_type, sle.voucher_no, sle.warehouse
		from `tabStock Ledger Entry` sle
		join `tabSerial and Batch Entry` sbe on sbe.parent = sle.serial_and_batch_bundle
		where sle.is_cancelled = 0 and sbe.batch_no = %s""",
		batch,
		as_dict=True,
	)
	known = _vouchers(rows)
	return [r for r in rows if (r.voucher_type, r.voucher_no) not in known]


def _vouchers(rows):
	names = defaultdict(set)
	for r in rows:
		names[r.voucher_type].add(r.voucher_no)
	found = {}
	if names["Purchase Receipt"]:
		for d in frappe.db.sql(
			"""select pr.name, s.supplier_name, pr.supplier_delivery_note as ref from `tabPurchase Receipt` pr
			left join `tabSupplier` s on s.name = pr.supplier where pr.name in %s""",
			(list(names["Purchase Receipt"]),),
			as_dict=True,
		):
			found[("Purchase Receipt", d.name)] = frappe._dict(
				kind="Receipt", origin=d.supplier_name, destination=None, reference=d.ref
			)
	if names["Delivery Note"]:
		for d in frappe.db.sql(
			"""select dn.name, dn.customer_name, dn.is_return,
				(select max(i.against_sales_order) from `tabDelivery Note Item` i where i.parent = dn.name) as ref
			from `tabDelivery Note` dn where dn.name in %s""",
			(list(names["Delivery Note"]),),
			as_dict=True,
		):
			found[("Delivery Note", d.name)] = frappe._dict(
				kind="Customer Return" if d.is_return else "Dispatch",
				origin=d.customer_name if d.is_return else None,
				destination=None if d.is_return else d.customer_name,
				reference=d.ref,
			)
	if names["Stock Entry"]:
		for d in frappe.get_all(
			"Stock Entry",
			filters={"name": ("in", list(names["Stock Entry"]))},
			fields=["name", "fdirt_kind", "fdirt_from", "fdirt_to", "remarks", "outgoing_stock_entry"],
		):
			v = frappe._dict(kind=d.fdirt_kind or "Other", origin=None, destination=None, reference=d.outgoing_stock_entry or d.remarks)
			start = location_name(d.fdirt_from) if d.fdirt_from else ""
			end = location_name(d.fdirt_to) if d.fdirt_to else ""
			if v.kind == "Transfer Sent":
				v.origin, v.destination = start, _("In transit to {0}").format(end)
			elif v.kind in ("Transfer Received", "Transfer Returned"):
				v.origin, v.destination = _("In transit from {0}").format(start), end
			elif v.kind in ("Disposed", "Returned to Supplier", "Lost in Transit"):
				v.destination = v.kind
			elif v.kind == "Adjustment":
				v.origin = v.destination = end
			found[("Stock Entry", d.name)] = v
	return found


def user_names(users):
	users = [u for u in users if u]
	if not users:
		return {}
	return dict(frappe.get_all("User", filters={"name": ("in", users)}, fields=["name", "full_name"], as_list=True))
