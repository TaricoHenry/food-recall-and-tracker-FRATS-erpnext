"""Customer orders, reservations and dispatch.

Orders are ERPNext Sales Orders. Confirming one submits it, and stock is reserved with
ERPNext Stock Reservation Entries, one per batch.
"""

import json

import frappe
from frappe import _
from frappe.utils import cstr, flt

from fdirt import stock
from fdirt.access import location_name, remember_denial, require
from fdirt.services import BlockedStock, _new_hold, _submit, already_done, finish, moving, quantity, required
from fdirt.stock import fmt

DRAFT, PENDING, PARTIAL, FULL, CANCELLED = "Draft", "Pending", "Partially Dispatched", "Fully Dispatched", "Cancelled"


# ------------------------------------------------------------------ Sales Order events
def before_validate(doc, method=None):
	doc.company = doc.company or stock.company()
	doc.reserve_stock = 0
	doc.order_type = "Sales"
	if doc.docstatus == 0 or doc.is_new():
		missing = [label for label, value in ((_("Customer"), doc.customer), (_("Requested delivery date"), doc.delivery_date)) if not value]
		missing += [_("Product line")] if not doc.items else []
		# Ask here: ERPNext would fill in a warehouse of its own that GFD does not use.
		missing += [_("Location")] if any(not (row.warehouse or doc.set_warehouse) for row in doc.items) else []
		if missing:
			frappe.throw(_("Missing: {0}").format(", ".join(missing)), frappe.MandatoryError)
	for row in doc.items:
		row.reserve_stock = 0
		row.warehouse = row.warehouse or doc.set_warehouse
		row.delivery_date = row.delivery_date or doc.delivery_date
	if doc.docstatus == 0:
		doc.fdirt_status = DRAFT


def validate(doc, method=None):
	for row in doc.items:
		if not frappe.db.get_value("Warehouse", row.warehouse, "fdirt_location"):
			frappe.throw(_("{0} can't supply orders.").format(location_name(row.warehouse)))
		require("order", row.warehouse)
		quantity(row.qty, row.item_code, _("Quantity of {0}").format(row.item_name or row.item_code))
		stock_uom = frappe.get_cached_value("Item", row.item_code, "stock_uom")
		if row.uom and row.uom != stock_uom:
			frappe.throw(_("{0} is counted in {1}, not {2}.").format(row.item_code, stock_uom, row.uom))


def before_submit(doc, method=None):
	"""Refuse a line with no stock at all; a short line is allowed (FR-048, PF11)."""
	stock.lock()
	left = {}
	for row in doc.items:
		key = (row.item_code, row.warehouse)
		if key not in left:
			left[key] = sum(r.available for r in stock.eligible(*key))
		if left[key] <= 0:
			message = _("{0} is not available at {1}, so the order can't be confirmed. You asked for {2}. Change the line, or keep the order as a draft.").format(
				row.item_name or row.item_code, location_name(row.warehouse), fmt(row.qty))
			# NFR-S3: say which batches are there and why they can't be used.
			blocked = [f"{p.batch} ({p.code}): {_(p.status)}, {p.why}" for p in stock.positions(None, [row.item_code], [row.warehouse]) if p.status != stock.AVAILABLE]
			if blocked:
				message += " " + _("Stock here that can't be used: {0}.").format("; ".join(blocked))
			frappe.throw(message, title=_("No stock available"))
		left[key] -= min(left[key], flt(row.qty))


def on_submit(doc, method=None):
	fill(doc.name)
	refresh_order(doc.name)


def before_cancel(doc, method=None):
	for row in doc.items:
		require("order", row.warehouse)
	stock.lock()
	if any(dispatched(doc.name).values()):
		frappe.throw(_("Order {0} has already been dispatched in part, so it can't be cancelled. Reduce its quantity instead.").format(doc.name))
	release(open_reservations(doc.name))


def on_cancel(doc, method=None):
	refresh_order(doc.name)


def on_trash(doc, method=None):
	if doc.docstatus != 0:
		frappe.throw(_("Only a draft order can be deleted. Order {0} stays in the history.").format(doc.name))


def on_update_after_submit(doc, method=None):
	refresh_order(doc.name)


# ------------------------------------------------------------------ quantities on an order
def dispatched(order):
	"""{order line: quantity sent}. A later return doesn't rewrite what was sent."""
	return {
		r[0]: flt(r[1])
		for r in frappe.db.sql(
			"""select i.so_detail, sum(i.qty) from `tabDelivery Note Item` i join `tabDelivery Note` d on d.name = i.parent
			where d.docstatus = 1 and d.is_return = 0 and i.against_sales_order = %s group by i.so_detail""",
			order,
		)
	}


def open_reservations(order=None, line=None, batch=None, warehouse=None):
	where = "".join(
		f" and {col} = %({key})s"
		for key, col, value in (
			("order", "sre.voucher_no", order), ("line", "sre.voucher_detail_no", line),
			("batch", "sbe.batch_no", batch), ("warehouse", "sre.warehouse", warehouse),
		)
		if value
	)
	return frappe.db.sql(
		f"""select sre.name, sre.voucher_no as `order`, sre.voucher_detail_no as line, sre.item_code as item,
			sre.warehouse, sbe.batch_no as batch, sbe.qty - sbe.delivered_qty as qty, sre.creation
		from `tabStock Reservation Entry` sre join `tabSerial and Batch Entry` sbe
			on sbe.parent = sre.name and sbe.parenttype = 'Stock Reservation Entry'
		where sre.docstatus = 1 and sre.status not in ('Delivered', 'Cancelled', 'Closed')
			and sbe.qty > sbe.delivered_qty {where}
		order by sre.creation, sre.name""",
		{"order": order, "line": line, "batch": batch, "warehouse": warehouse},
		as_dict=True,
	)


def refresh_order(order):
	"""Work out reserved, unallocated, dispatched and outstanding for the order (FR-044, FR-046, FR-048)."""
	doc = frappe.db.get_value("Sales Order", order, ["docstatus"], as_dict=True)
	lines = frappe.get_all("Sales Order Item", filters={"parent": order}, fields=["name", "qty"])
	sent, booked = dispatched(order), {}
	bad = False
	reservations = open_reservations(order)
	info = stock.batches_info({r.batch for r in reservations})
	for r in reservations:
		booked[r.line] = booked.get(r.line, 0) + flt(r.qty)
		bad = bad or bool(stock.batch_block(info[r.batch]))
	short = 0.0
	for line in lines:
		out = max(0.0, flt(line.qty - sent.get(line.name, 0), 3))
		held = flt(booked.get(line.name, 0), 3)
		unallocated = max(0.0, flt(out - held, 3)) if doc.docstatus == 1 else 0.0
		short += unallocated
		frappe.db.set_value(
			"Sales Order Item", line.name,
			{"fdirt_dispatched": sent.get(line.name, 0), "fdirt_outstanding": out if doc.docstatus != 2 else 0,
				"fdirt_reserved": held, "fdirt_unallocated": unallocated},
			update_modified=False,
		)
	total, done = sum(flt(x.qty) for x in lines), sum(min(sent.get(x.name, 0), flt(x.qty)) for x in lines)
	status = (
		CANCELLED if doc.docstatus == 2 else DRAFT if doc.docstatus == 0
		else FULL if flt(done, 3) >= flt(total, 3) else PARTIAL if done else PENDING
	)
	before = frappe.db.get_value("Sales Order", order, ["fdirt_status", "fdirt_reallocate"], as_dict=True)
	flag = int(doc.docstatus == 1 and (bad or _over_held(reservations)))
	if before.fdirt_status != status or before.fdirt_reallocate != flag:
		frappe.db.set_value("Sales Order", order, {"fdirt_status": status, "fdirt_reallocate": flag}, update_modified=False)
	return status


def _over_held(reservations):
	"""True when a hold at the location has taken stock this order was counting on."""
	for r in {(x.batch, x.warehouse) for x in reservations}:
		p = stock.position(*r)
		if flt(p.on_hand - p.held - p.reserved, 3) < 0:
			return True
	return False


def refresh_orders_for(batch=None):
	for order in {r.order for r in open_reservations(batch=batch)}:
		refresh_order(order)


# ------------------------------------------------------------------ reserving
def _reserve(line, batch, warehouse, qty):
	doc = frappe.get_doc({
		"doctype": "Stock Reservation Entry", "voucher_type": "Sales Order", "voucher_no": line.parent,
		"voucher_detail_no": line.name, "voucher_qty": line.qty, "item_code": line.item_code, "warehouse": warehouse,
		"available_qty": qty, "reserved_qty": qty, "stock_uom": line.stock_uom, "company": stock.company(),
		"has_batch_no": 1, "has_serial_no": 0, "reservation_based_on": "Serial and Batch",
		"sb_entries": [{"batch_no": batch, "qty": qty, "warehouse": warehouse}],
	})
	with moving():
		return _submit(doc)


def _lines(order):
	return frappe.get_all(
		"Sales Order Item", filters={"parent": order},
		fields=["name", "parent", "item_code", "item_name", "qty", "stock_uom", "warehouse", "idx"], order_by="idx",
	)


def fill(order):
	"""Reserve what the order still needs, earliest expiry first. Returns how much was added."""
	sent, added = dispatched(order), 0.0
	booked = {}
	for r in open_reservations(order):
		booked[r.line] = booked.get(r.line, 0) + flt(r.qty)
	for line in _lines(order):
		need = flt(line.qty - sent.get(line.name, 0) - booked.get(line.name, 0), 3)
		for p in stock.eligible(line.item_code, line.warehouse) if need > 0 else ():
			take = min(need, p.available)
			_reserve(line, p.batch, line.warehouse, take)
			need, added = flt(need - take, 3), added + take
			if need <= 0:
				break
	return added


def release(reservations):
	for name in dict.fromkeys(r.name for r in reservations):
		doc = frappe.get_doc("Stock Reservation Entry", name)
		doc.flags.ignore_permissions = True
		with moving():
			doc.cancel()


def _restore(line, before, cap):
	"""Put back reservations that were lifted while the order changed, up to `cap`."""
	for r in before:
		take = flt(min(r.qty, cap), 3)
		if take <= 0:
			continue
		p = stock.position(r.batch, r.warehouse)
		take = flt(min(take, p.on_hand - p.reserved), 3)
		if take > 0:
			_reserve(line, r.batch, r.warehouse, take)
			cap = flt(cap - take, 3)


def free_reservations(batch, warehouse, qty):
	"""Stock has gone, so take it back from the newest orders."""
	for r in reversed(open_reservations(batch=batch, warehouse=warehouse)):
		if qty <= 0:
			break
		line = next(x for x in _lines(r.order) if x.name == r.line)
		release([r])
		if r.qty > qty:
			_reserve(line, batch, warehouse, flt(r.qty - qty, 3))
		qty = flt(qty - r.qty, 3)
		refresh_order(r.order)


def _open_order(order):
	doc = frappe.get_doc("Sales Order", order) if order and frappe.db.exists("Sales Order", order) else None
	if not doc:
		frappe.throw(_("Order {0} was not found.").format(order or ""), frappe.DoesNotExistError)
	if doc.fdirt_status not in (PENDING, PARTIAL) or doc.docstatus != 1:
		frappe.throw(_("Order {0} is {1}, so this can't be done.").format(doc.name, _(doc.fdirt_status or DRAFT)))
	return doc


@frappe.whitelist(methods=["POST"])
def reallocate(order=None):
	"""Swap reservations on blocked batches for good stock (FR-063, FR-080)."""
	require("order")
	doc = _open_order(order)
	for row in doc.items:
		require("order", row.warehouse)
	stock.lock()
	info = stock.batches_info({r.batch for r in open_reservations(order)})
	release([r for r in open_reservations(order) if stock.batch_block(info[r.batch])])
	for key in {(r.batch, r.warehouse) for r in open_reservations(order)}:
		p = stock.position(*key)
		over = flt(p.reserved + p.held - p.on_hand, 3)
		for r in reversed(open_reservations(order, batch=key[0], warehouse=key[1])) if over > 0 else ():
			if over > 0:
				line = next(x for x in _lines(order) if x.name == r.line)
				release([r])
				if r.qty > over:
					_reserve(line, r.batch, r.warehouse, flt(r.qty - over, 3))
				over = flt(over - r.qty, 3)
	fill(order)
	refresh_order(order)
	short = sum(flt(x.fdirt_unallocated) for x in frappe.get_doc("Sales Order", order).items)
	return {"unallocated": short, "message": _("{0} is fully allocated.").format(order) if not short else _("{0} still has {1} unallocated.").format(order, fmt(short))}


@frappe.whitelist(methods=["POST"])
def change_quantity(order=None, line=None, qty=None):
	"""FR-051: reducing a line releases what it no longer needs."""
	from erpnext.controllers.accounts_controller import update_child_qty_rate

	require("order")
	doc = _open_order(order)
	row = next((x for x in doc.items if x.name == line), None)
	if not row:
		frappe.throw(_("That line is not on order {0}.").format(order))
	require("order", row.warehouse)
	qty = quantity(qty, row.item_code)
	stock.lock()
	sent = dispatched(order).get(line, 0)
	if qty < sent:
		frappe.throw(_("{0} has already been dispatched, so the quantity can't go below that.").format(fmt(sent)))
	before = open_reservations(order, line)
	release(before)
	rows = [
		{"docname": x.name, "item_code": x.item_code, "qty": qty if x.name == line else x.qty, "rate": x.rate, "uom": x.uom,
			"conversion_factor": 1, "delivery_date": cstr(x.delivery_date), "description": x.description, "idx": x.idx}
		for x in doc.items
	]
	doc.check_permission("write")
	update_child_qty_rate("Sales Order", json.dumps(rows), order)
	_restore(next(x for x in _lines(order) if x.name == line), before, flt(qty - sent, 3))
	fill(order)
	refresh_order(order)
	return {"message": _("{0} is now {1}.").format(row.item_name, fmt(qty))}


# ------------------------------------------------------------------ dispatch
def refuse(b, warehouse, status, why):
	"""Name the batch, its status and the reason (NFR-S3), and log it."""
	message = _("Batch {0} ({1}) at {2} can't be dispatched. Status: {3}, because {4}.").format(
		b.name, b.code, location_name(warehouse), _(status), why)
	remember_denial("dispatch", message)
	frappe.throw(message, BlockedStock, title=_("Dispatch refused"))


@frappe.whitelist()
def dispatch_options(order):
	"""What to send, with suggested batches in the order they should leave (FR-059, FR-060)."""
	require("dispatch")
	doc = _open_order(order)
	for row in doc.items:
		require("dispatch", row.warehouse)
	lines = []
	for row in doc.items:
		out = flt(row.fdirt_outstanding, 3)
		if out <= 0:
			continue
		booked = {}
		for r in open_reservations(order, row.name):
			booked[r.batch] = booked.get(r.batch, 0) + flt(r.qty)
		others = _booked_on_other_lines(order, row.name, row.warehouse)
		choices, left = [], out
		rows = stock.positions(None, [row.item_code], [row.warehouse], exclude_order=order)
		for p in sorted(rows, key=stock.pick_order):
			usable = max(0.0, flt(p.available - others.get(p.batch, 0), 3)) if p.status == stock.AVAILABLE else 0.0
			choices.append({
				"batch": p.batch, "code": p.code, "supplier": p.supplier_name, "expiry_date": p.expiry_date,
				"best_before": p.best_before, "received": p.received, "status": p.status, "why": p.why,
				"available": usable, "reserved": booked.get(p.batch, 0), "suggested": 0.0,
			})
		# What was reserved goes first; both lists are already in expiry order.
		for want_reserved in (True, False):
			for c in choices:
				limit = c["reserved"] if want_reserved else c["available"] - c["suggested"]
				take = flt(max(0.0, min(left, limit, c["available"] - c["suggested"])), 3)
				c["suggested"], left = flt(c["suggested"] + take, 3), flt(left - take, 3)
		lines.append({
			"line": row.name, "item": row.item_code, "item_name": row.item_name, "uom": row.stock_uom, "warehouse": row.warehouse,
			"location": location_name(row.warehouse), "ordered": row.qty, "dispatched": row.fdirt_dispatched, "outstanding": out, "batches": choices,
		})
	return {"order": doc.name, "customer": doc.customer_name, "status": doc.fdirt_status, "lines": lines}


def _booked_on_other_lines(order, line, warehouse):
	found = {}
	for r in open_reservations(order, warehouse=warehouse):
		if r.line != line:
			found[r.batch] = found.get(r.batch, 0) + flt(r.qty)
	return found


@frappe.whitelist(methods=["POST"])
def dispatch_order(order=None, lines=None, request_id=None):
	"""All or nothing. lines: [{line, batch, warehouse, qty}] (FR-056 to FR-064)."""
	require("dispatch")
	required({_("Order"): order})
	lines = json.loads(lines) if isinstance(lines, str) else (lines or [])
	if not isinstance(lines, list) or not lines:
		frappe.throw(_("Choose at least one batch to dispatch."), frappe.MandatoryError)
	for x in lines:
		required({_("Order line"): x.get("line"), _("Batch"): x.get("batch"), _("Location"): x.get("warehouse"), _("Quantity"): x.get("qty")})
		require("dispatch", x["warehouse"])
	stock.lock()
	if done := already_done("dispatch", request_id):
		return done
	doc = _open_order(order)
	rows = {r.name: r for r in doc.items}
	per_line, per_stock, sent = {}, {}, dispatched(order)
	for x in lines:
		row = rows.get(x["line"])
		if not row:
			frappe.throw(_("That line is not on order {0}.").format(order))
		b = stock.batch_info(x["batch"])
		if b.item != row.item_code:
			frappe.throw(_("Batch {0} is {1}, but the order line is {2}.").format(b.name, b.item_name, row.item_name))
		if not frappe.db.get_value("Warehouse", x["warehouse"], "fdirt_location"):
			frappe.throw(_("Location {0} was not found.").format(x["warehouse"]))
		x["qty"] = quantity(x["qty"], b.item)
		p = stock.position(b.name, x["warehouse"], exclude_order=order)
		if p.status != stock.AVAILABLE:
			refuse(b, x["warehouse"], p.status, p.why)
		per_line[row.name] = flt(per_line.get(row.name, 0) + x["qty"], 3)
		key = (b.name, x["warehouse"])
		per_stock[key] = flt(per_stock.get(key, 0) + x["qty"], 3)
		if per_stock[key] > p.available:
			frappe.throw(
				_("{0} has only {1} {2} of batch {3} free for this order. You asked for {4}, which is {5} short. Dispatch {1} now and the rest stays outstanding.").format(
					p.location, fmt(p.available), b.stock_uom, b.name, fmt(per_stock[key]), fmt(per_stock[key] - p.available)),
				title=_("Not enough stock"),
			)
	for name, qty in per_line.items():
		out = flt(rows[name].qty - sent.get(name, 0), 3)
		if qty > out:
			frappe.throw(_("{0} has only {1} outstanding on this order. You asked for {2}.").format(rows[name].item_name, fmt(out), fmt(qty)))

	# Lift this order's reservations, send the stock, then put back what is still needed.
	before = open_reservations(order)
	release(before)
	note = frappe.get_doc({
		"doctype": "Delivery Note", "customer": doc.customer, "company": doc.company, "currency": doc.currency,
		"selling_price_list": doc.selling_price_list, "conversion_rate": doc.conversion_rate, "ignore_pricing_rule": 1,
		"items": [{
			"item_code": rows[x["line"]].item_code, "qty": x["qty"], "uom": rows[x["line"]].stock_uom, "stock_uom": rows[x["line"]].stock_uom,
			"conversion_factor": 1, "warehouse": x["warehouse"], "batch_no": x["batch"], "use_serial_batch_fields": 1, "rate": rows[x["line"]].rate,
			"against_sales_order": order, "so_detail": x["line"], "allow_zero_valuation_rate": 1,
		} for x in lines],
	})
	with moving():
		_submit(note)
	for r in before:
		r.qty = flt(r.qty)
	for x in lines:
		left = x["qty"]
		for r in before:
			if r.line == x["line"] and r.batch == x["batch"] and r.warehouse == x["warehouse"] and left > 0:
				used = min(left, r.qty)
				r.qty, left = flt(r.qty - used, 3), flt(left - used, 3)
	for line in _lines(order):
		out = flt(line.qty - sent.get(line.name, 0) - per_line.get(line.name, 0), 3)
		_restore(line, [r for r in before if r.line == line.name], out)
	status = refresh_order(order)
	frappe.db.set_value("Delivery Note", note.name, "fdirt_order_status", status, update_modified=False)
	return finish(request_id, "Delivery Note", note.name, _("Dispatched as {0}. Order {1} is now {2}.").format(note.name, order, _(status)), order_status=status)


# ------------------------------------------------------------------ returns
def returned(delivery_note):
	return {
		r[0]: flt(-r[1])
		for r in frappe.db.sql(
			"""select i.dn_detail, sum(i.qty) from `tabDelivery Note Item` i join `tabDelivery Note` d on d.name = i.parent
			where d.docstatus = 1 and d.is_return = 1 and d.return_against = %s group by i.dn_detail""",
			delivery_note,
		)
	}


@frappe.whitelist(methods=["POST"])
def record_return(delivery_note=None, lines=None, reason=None, request_id=None):
	"""FR-054: returned stock is counted, and quarantined until a manager decides."""
	require("return")
	required({_("Dispatch"): delivery_note, _("Reason"): reason})
	lines = json.loads(lines) if isinstance(lines, str) else (lines or [])
	doc = frappe.get_doc("Delivery Note", delivery_note)
	if doc.docstatus != 1 or doc.is_return:
		frappe.throw(_("{0} is not a completed dispatch.").format(delivery_note))
	rows = {r.name: r for r in doc.items}
	stock.lock()
	if done := already_done("return", request_id):
		return done
	back, items = returned(delivery_note), []
	for x in lines:
		row = rows.get(x.get("line"))
		if not row:
			frappe.throw(_("That line is not on {0}.").format(delivery_note))
		require("return", row.warehouse)
		qty = quantity(x.get("qty"), row.item_code)
		back[row.name] = flt(back.get(row.name, 0) + qty, 3)
		if back[row.name] > row.qty:
			frappe.throw(_("Only {0} of {1} was sent, so {2} can't come back.").format(fmt(row.qty), row.item_name, fmt(back[row.name])))
		items.append((row, qty))
	if not items:
		frappe.throw(_("Enter the quantity that came back."), frappe.MandatoryError)
	note = frappe.get_doc({
		"doctype": "Delivery Note", "is_return": 1, "return_against": doc.name, "customer": doc.customer, "company": doc.company,
		"currency": doc.currency, "selling_price_list": doc.selling_price_list, "conversion_rate": doc.conversion_rate,
		"ignore_pricing_rule": 1, "fdirt_reason": reason,
		"items": [{
			"item_code": row.item_code, "qty": -qty, "uom": row.uom, "stock_uom": row.stock_uom, "conversion_factor": 1,
			"warehouse": row.warehouse, "batch_no": row.batch_no, "use_serial_batch_fields": 1, "rate": row.rate,
			"against_sales_order": row.against_sales_order, "so_detail": row.so_detail, "dn_detail": row.name, "allow_zero_valuation_rate": 1,
		} for row, qty in items],
	})
	with moving():
		_submit(note)
	for row, qty in items:
		_new_hold(row.batch_no, row.warehouse, qty, "Returned", reason, note.name)
	for order in {row.against_sales_order for row, _q in items if row.against_sales_order}:
		refresh_order(order)
	return finish(request_id, "Delivery Note", note.name, _("Return {0} recorded. The stock is quarantined until a manager decides what to do with it.").format(note.name))


# ------------------------------------------------------------------ lists
def orders_needing_stock(warehouses=None):
	"""Open orders with nothing behind part of them, or with a reservation on a blocked batch."""
	rows = frappe.db.sql(
		"""select so.name as `order`, so.customer_name as customer, so.fdirt_status as status, so.delivery_date, i.name as line,
			i.item_code as item, i.item_name, i.warehouse, i.qty, i.fdirt_dispatched as dispatched, i.fdirt_outstanding as outstanding, i.stock_uom as uom
		from `tabSales Order` so join `tabSales Order Item` i on i.parent = so.name
		where so.docstatus = 1 and so.fdirt_status in ('Pending', 'Partially Dispatched') and i.fdirt_outstanding > 0
		order by so.delivery_date, so.name, i.idx""",
		as_dict=True,
	)
	booked = {}
	for r in open_reservations():
		booked.setdefault(r.line, []).append(r)
	info = stock.batches_info({r.batch for x in booked.values() for r in x})
	places = {(r.batch, r.warehouse): r for r in stock.positions(list(info))} if info else {}
	out = []
	for r in rows:
		if warehouses is not None and r.warehouse not in warehouses:
			continue
		held, reasons = 0.0, []
		for x in booked.get(r.line, ()):
			p = places.get((x.batch, x.warehouse))
			block = stock.batch_block(info[x.batch])
			if block:
				reasons.append(_("Batch {0}: {1}").format(x.batch, _(block[0])))
			elif p and flt(p.on_hand - p.held - p.reserved, 3) < 0:
				reasons.append(_("Batch {0}: held at {1}").format(x.batch, p.location))
			else:
				held += flt(x.qty)
		short = flt(r.outstanding - held, 3)
		if short <= 0 and not reasons:
			continue
		r.update(location=location_name(r.warehouse), secured=flt(held, 3), short=short, reason="; ".join(reasons) or _("Not enough stock"), blocked=bool(reasons))
		out.append(r)
	return out


def nightly():
	"""Dates pass overnight, so batches expire and orders lose their stock (FR-063)."""
	from fdirt.services import refresh_batch

	for name in frappe.get_all("Batch", pluck="name"):
		refresh_batch(name)
	for order in {r.order for r in open_reservations()}:
		refresh_order(order)
