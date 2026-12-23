"""The one place that changes stock.

Each function checks permission, locks the product, checks the rules, then lets ERPNext
write its own Purchase Receipt, Stock Entry or Delivery Note. Nothing is saved unless
all of it is saved. ERPNext's own forms cannot move stock: see guards.stock_ledger_entry.
"""

import hashlib
import math
from contextlib import contextmanager

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, formatdate, getdate, now_datetime, nowtime, today

from fdirt import stock
from fdirt.access import can, location_name, remember_denial, require
from fdirt.stock import fmt


class BlockedStock(frappe.ValidationError):
	"""Stock that must not go to a customer."""


# ------------------------------------------------------------------ helpers
@contextmanager
def moving():
	before = frappe.flags.fdirt_moving
	frappe.flags.fdirt_moving = True
	try:
		yield
	finally:
		frappe.flags.fdirt_moving = before


def already_done(action, request_id):
	"""Record this request, or return what the first copy of it did (FR-040)."""
	request_id = cstr(request_id).strip()
	if not request_id:
		frappe.throw(_("This request has no ID, so it can't be protected from being recorded twice."))
	if len(request_id) > 100:
		frappe.throw(_("The request ID is too long."))
	done = frappe.db.get_value(
		"Processed Request", request_id, ["action", "reference_doctype", "reference_name"], as_dict=True
	)
	if not done:
		try:
			frappe.db.sql(
				"""insert into `tabProcessed Request` (name, creation, modified, owner, modified_by, action)
				values (%s, now(), now(), %s, %s, %s)""",
				(request_id, frappe.session.user, frappe.session.user, action),
			)
			return None
		except Exception as e:
			if not frappe.db.is_duplicate_entry(e):
				raise
			done = frappe.db.get_value(
				"Processed Request", request_id, ["action", "reference_doctype", "reference_name"], as_dict=True
			)
	if done.action != action:
		frappe.throw(_("This request ID was already used for something else."))
	return {
		"duplicate": True,
		"doctype": done.reference_doctype,
		"name": done.reference_name,
		"message": _("This was already recorded as {0}. Nothing was added.").format(done.reference_name),
	}


def finish(request_id, doctype, name, message, **extra):
	frappe.db.set_value(
		"Processed Request", cstr(request_id).strip(),
		{"reference_doctype": doctype, "reference_name": name}, update_modified=False,
	)
	return {"duplicate": False, "doctype": doctype, "name": name, "message": message, **extra}


def required(values):
	missing = [label for label, value in values.items() if value is None or not cstr(value).strip()]
	if missing:
		frappe.throw(_("Missing: {0}").format(", ".join(missing)), frappe.MandatoryError, title=_("Missing information"))


def quantity(value, item=None, label=None, allow_negative=False):
	label = label or _("Quantity")
	try:
		if isinstance(value, bool):
			raise ValueError
		number = float(cstr(value).strip())
	except ValueError:
		frappe.throw(_("{0} must be a number.").format(label))
	if not math.isfinite(number) or abs(number) > 1e9:
		frappe.throw(_("{0} must be a number.").format(label))
	if number == 0 or (number < 0 and not allow_negative):
		frappe.throw(_("{0} must be more than zero.").format(label) if not allow_negative else _("{0} can't be zero.").format(label))
	if abs(number - round(number, 3)) > 1e-9:
		frappe.throw(_("{0} can have at most three decimal places.").format(label))
	if item:
		uom = frappe.get_cached_value("Item", item, "stock_uom")
		if frappe.get_cached_value("UOM", uom, "must_be_whole_number") and number != int(number):
			frappe.throw(_("{0} must be a whole number of {1}.").format(label, uom))
	return flt(number, 3)


def as_date(value, label):
	if not value:
		return None
	try:
		return getdate(value)
	except Exception:
		frappe.throw(_("{0} is not a valid date.").format(label))


def valid_location(warehouse, label=None):
	row = frappe.db.get_value(
		"Warehouse", warehouse, ["name", "disabled", "fdirt_location"], as_dict=True
	) if warehouse else None
	if not row or not row.fdirt_location:
		frappe.throw(_("{0} was not found.").format(label or _("Location")), frappe.DoesNotExistError)
	if row.disabled:
		frappe.throw(_("{0} is not in use.").format(location_name(warehouse)))
	return row.name


def _submit(doc):
	doc.flags.ignore_permissions = True
	doc.insert()
	doc.submit()
	return doc


def _stock_entry(kind, batch, qty, source=None, target=None, note=None, **fields):
	"""One batch, one movement."""
	b = stock.batch_info(batch)
	purpose = "Material Transfer" if source and target else "Material Issue" if source else "Material Receipt"
	header = {k: fields.pop(k) for k in list(fields) if k not in ("ste_detail", "against_stock_entry")}
	doc = frappe.get_doc(
		{
			"doctype": "Stock Entry",
			"stock_entry_type": purpose,
			"purpose": purpose,
			"company": stock.company(),
			"fdirt_kind": kind,
			"remarks": note,
			**header,
			"items": [
				{
					"item_code": b.item,
					"qty": qty,
					"uom": b.stock_uom,
					"stock_uom": b.stock_uom,
					"conversion_factor": 1,
					"transfer_qty": qty,
					"s_warehouse": source,
					"t_warehouse": target,
					"batch_no": batch,
					"use_serial_batch_fields": 1,
					"allow_zero_valuation_rate": 1,
					**fields,
				}
			],
		}
	)
	with moving():
		return _submit(doc)


# ------------------------------------------------------------------ receiving
def identity(item, supplier, code):
	"""FR-011: product, supplier and printed code together. Case, zeros and spaces all count."""
	return hashlib.sha256("\x1f".join((cstr(item), cstr(supplier), cstr(code))).encode()).hexdigest()


@frappe.whitelist(methods=["POST"])
def receive_delivery(
	supplier=None, item=None, supplier_batch_code=None, qty=None, warehouse=None, received_date=None,
	delivery_reference=None, uom=None, expiry_date=None, best_before=None, expected_qty=None, notes=None,
	request_id=None,
):
	"""FR-011 to FR-023."""
	require("receive", warehouse)
	code = cstr(supplier_batch_code)
	required({
		_("Supplier"): supplier, _("Product"): item, _("Batch code"): code, _("Received date"): received_date,
		_("Quantity"): qty, _("Unit"): uom, _("Location"): warehouse, _("Delivery reference"): delivery_reference,
	})
	warehouse = valid_location(warehouse)
	product = frappe.db.get_value("Item", item, ["name", "disabled", "stock_uom", "fdirt_expiry_required"], as_dict=True)
	if not product:
		frappe.throw(_("Product {0} was not found.").format(item), frappe.DoesNotExistError)
	if product.disabled:
		frappe.throw(_("Product {0} is inactive.").format(item))
	vendor = frappe.db.get_value("Supplier", supplier, ["name", "disabled", "supplier_name"], as_dict=True)
	if not vendor:
		frappe.throw(_("Supplier {0} was not found.").format(supplier), frappe.DoesNotExistError)
	if vendor.disabled:
		frappe.throw(_("Supplier {0} is inactive.").format(vendor.supplier_name))
	if uom != product.stock_uom:
		frappe.throw(_("{0} is counted in {1}, not {2}.").format(item, product.stock_uom, uom))
	item, supplier = product.name, vendor.name
	qty = quantity(qty, item)
	expected = quantity(expected_qty, item, _("Expected quantity")) if cstr(expected_qty).strip() else None
	received = as_date(received_date, _("Received date"))
	if received > getdate(today()):
		frappe.throw(_("The received date can't be in the future."))
	expiry, best = as_date(expiry_date, _("Expiry date")), as_date(best_before, _("Best-before date"))
	if len(code) > 140:
		frappe.throw(_("The batch code is too long."))
	if frappe.utils.sanitize_html(code) != code:
		frappe.throw(_("The batch code can't contain HTML tags."))

	stock.lock()
	if done := already_done("receive", request_id):
		return done
	key = identity(item, supplier, code)
	batch = frappe.db.get_value("Batch", {"fdirt_identity": key}, ["name", "expiry_date", "fdirt_best_before", "fdirt_first_received"], as_dict=True)
	new = not batch
	if batch:
		for label, given, known in (
			(_("expiry date"), expiry, batch.expiry_date), (_("best-before date"), best, batch.fdirt_best_before),
		):
			if given and known and given != getdate(known):
				frappe.throw(_("Batch {0} already has {1} {2}, not {3}. Check the label, or ask a manager to correct the batch.").format(
					batch.name, label, formatdate(known), formatdate(given)))
			if given and not known:
				frappe.throw(_("Batch {0} was saved without a {1}. Ask a manager to correct the batch first, then record this delivery.").format(batch.name, label))
		repeat = frappe.db.sql(
			"""select pr.name from `tabPurchase Receipt` pr join `tabPurchase Receipt Item` i on i.parent = pr.name
			where pr.docstatus = 1 and pr.supplier_delivery_note = %s and pr.posting_date = %s
				and i.batch_no = %s and i.warehouse = %s limit 1""",
			(cstr(delivery_reference).strip(), received, batch.name, warehouse),
		)
		if repeat:
			frappe.throw(_("Delivery {0} of this batch is already recorded at {1} as {2}.").format(
				delivery_reference, location_name(warehouse), repeat[0][0]))
		name = batch.name
		if not batch.fdirt_first_received or received < getdate(batch.fdirt_first_received):
			frappe.db.set_value("Batch", name, "fdirt_first_received", received)
	else:
		doc = frappe.get_doc({
			"doctype": "Batch", "item": item, "supplier": supplier, "stock_uom": product.stock_uom,
			"fdirt_supplier_batch_code": code, "fdirt_identity": key, "expiry_date": expiry,
			"fdirt_best_before": best, "fdirt_first_received": received,
		})
		doc.flags.ignore_permissions = True
		doc.insert()
		name = doc.name

	receipt = frappe.get_doc({
		"doctype": "Purchase Receipt", "supplier": supplier, "company": stock.company(), "set_posting_time": 1,
		"posting_date": received, "posting_time": nowtime(), "supplier_delivery_note": cstr(delivery_reference).strip(),
		"remarks": notes, "fdirt_expected_qty": expected or 0,
		"fdirt_difference": flt(expected - qty, 3) if expected else 0,
		"items": [{
			"item_code": item, "qty": qty, "received_qty": qty, "uom": uom, "stock_uom": uom, "conversion_factor": 1,
			"warehouse": warehouse, "batch_no": name, "use_serial_batch_fields": 1, "rate": 0,
			"allow_zero_valuation_rate": 1,
		}],
	})
	with moving():
		_submit(receipt)
	refresh_batch(name)

	message = _("Recorded {0} {1} at {2}.").format(fmt(qty), uom, location_name(warehouse))
	message += " " + (_("New batch {0}.") if new else _("Added to existing batch {0}.")).format(name)
	if expected and expected != qty:
		message += " " + _("Expected {0}, so {1} {2} is noted against {3}.").format(
			fmt(expected), fmt(abs(expected - qty)), _("short") if expected > qty else _("extra"), delivery_reference)
	if product.fdirt_expiry_required and not (expiry if new else batch.expiry_date):
		message += " " + _("The expiry date is missing, so the batch is on hold until a manager corrects it.")
	return finish(request_id, receipt.doctype, receipt.name, message, batch=name, new_batch=new)


@frappe.whitelist(methods=["POST"])
def correct_batch_dates(batch=None, expiry_date=None, best_before=None, reason=None):
	"""Clears the correction list (FR-019)."""
	require("correct_dates")
	required({_("Batch"): batch, _("Reason"): reason})
	b = stock.batch_info(batch)
	expiry, best = as_date(expiry_date, _("Expiry date")), as_date(best_before, _("Best-before date"))
	if b.expiry_required and not expiry:
		frappe.throw(_("{0} needs an expiry date.").format(b.item_name))
	stock.lock()
	doc = frappe.get_doc("Batch", batch)
	doc.expiry_date, doc.fdirt_best_before = expiry, best
	doc.flags.ignore_permissions = True
	doc.flags.fdirt_reason = reason
	doc.flags.fdirt_dates_ok = True
	doc.save()
	refresh_batch(batch)
	return {"message": _("The dates of {0} were corrected.").format(batch)}


def refresh_batch(batch):
	"""Keep the status shown on the Batch record current. The rules never rely on this field."""
	b = stock.batches_info([batch])[batch]
	block = stock.batch_block(b)
	frappe.db.set_value("Batch", batch, "fdirt_status", block[0] if block else stock.AVAILABLE, update_modified=False)


# ------------------------------------------------------------------ transfers
@frappe.whitelist(methods=["POST"])
def send_transfer(batch=None, from_warehouse=None, to_warehouse=None, qty=None, reason=None, request_id=None):
	"""FR-026, FR-027, FR-034, FR-039."""
	require("transfer", from_warehouse)
	required({_("Batch"): batch, _("From"): from_warehouse, _("To"): to_warehouse, _("Quantity"): qty})
	source, target = valid_location(from_warehouse), valid_location(to_warehouse)
	if source == target:
		frappe.throw(_("Choose a different location to send the stock to."))
	b = stock.batch_info(batch)
	qty = quantity(qty, b.item)
	stock.lock()
	if done := already_done("transfer", request_id):
		return done
	p = stock.position(batch, source)
	if p.issue_status == "Confirmed Recall":
		remember_denial("transfer", _("{0} is recalled").format(batch))
		frappe.throw(_("Batch {0} is Recalled, so it can't be moved. A manager can dispose of it or return it to the supplier.").format(batch), BlockedStock)
	held_move = stock.is_safety_held(p) or p.held >= p.on_hand > 0 and p.status == "On Hold"
	if held_move:
		if not cstr(reason).strip():
			require("move_held", source)
			frappe.throw(_("Batch {0} is On Hold. Enter a reason to authorise the move.").format(batch), frappe.MandatoryError)
		require("move_held", source)
		free = flt(p.on_hand - p.reserved, 3)
	else:
		free = flt(p.on_hand - p.held - p.reserved, 3)
	if qty > p.on_hand:
		frappe.throw(_("{0} has only {1} {2} of batch {3}. You asked for {4}.").format(p.location, fmt(p.on_hand), p.stock_uom, batch, fmt(qty)))
	if qty > free:
		frappe.throw(_("Only {0} {1} of batch {2} can be moved from {3}: {4} on hand, {5} held, {6} reserved for orders.").format(
			fmt(max(free, 0)), p.stock_uom, batch, p.location, fmt(p.on_hand), fmt(p.held), fmt(p.reserved)))
	local = _local_holds(batch, source) if held_move else []
	if local and not any(h.whole_location for h in local) and qty != p.on_hand:
		frappe.throw(_("Held stock has to be moved together. Move all {0}.").format(fmt(p.on_hand)))
	entry = _stock_entry(
		"Transfer Sent", batch, qty, source, stock.transit_warehouse(), reason, add_to_transit=1,
		fdirt_from=source, fdirt_to=target, fdirt_authorised_by=frappe.session.user if held_move else None,
	)
	_carry_holds(local, entry.name, qty, p.on_hand)
	message = _("Sent {0} {1} of {2} to {3}. It stays in transit until {3} confirms it.").format(fmt(qty), p.stock_uom, batch, location_name(target))
	return finish(request_id, "Stock Entry", entry.name, message)


def _local_holds(batch, warehouse):
	return frappe.get_all(
		"Stock Hold", filters={"batch": batch, "warehouse": warehouse, "status": "Active"},
		fields=["name", "qty", "whole_location", "hold_type", "reason"],
	)


def _carry_holds(local, transfer, moved, on_hand):
	"""A local hold follows its stock: it is closed at the source and opened again on arrival."""
	for h in local:
		frappe.db.set_value("Stock Entry", transfer, "fdirt_hold", h.name, update_modified=False)
		if moved >= on_hand:
			frappe.db.set_value("Stock Hold", h.name, {"status": "Moved", "closed_by": frappe.session.user, "closed_on": now_datetime(), "outcome_reason": _("Moved with transfer {0}").format(transfer)})


def open_transfers(warehouses=None):
	"""Sent, and not yet fully accounted for."""
	rows = frappe.db.sql(
		"""select se.name, se.posting_date, se.fdirt_from, se.fdirt_to, d.name as detail, d.item_code as item,
			d.item_name, d.batch_no as batch, d.qty as sent, d.transferred_qty, d.stock_uom, se.owner, se.fdirt_hold,
			b.fdirt_supplier_batch_code as code,
			(select t.name from `tabTransfer Discrepancy` t where t.transfer = se.name and t.status = 'Open' limit 1) as discrepancy
		from `tabStock Entry` se join `tabStock Entry Detail` d on d.parent = se.name
		join `tabBatch` b on b.name = d.batch_no
		where se.docstatus = 1 and se.fdirt_kind = 'Transfer Sent' order by se.creation""",
		as_dict=True,
	)
	lost = _lost_in_transit()
	out = []
	for r in rows:
		r.remaining = flt(r.sent - flt(r.transferred_qty) - lost.get(r.name, 0), 3)
		if r.remaining <= 0 or (warehouses is not None and r.fdirt_to not in warehouses and r.fdirt_from not in warehouses):
			continue
		r.origin, r.destination = location_name(r.fdirt_from), location_name(r.fdirt_to)
		out.append(r)
	return out


def _lost_in_transit():
	return dict(frappe.db.sql(
		"select transfer, sum(qty_missing) from `tabTransfer Discrepancy` where resolution = 'Lost' and status = 'Resolved' group by transfer"
	))


def _transfer(name):
	row = next((t for t in open_transfers() if t.name == name), None)
	if not row:
		frappe.throw(_("Transfer {0} has nothing left to confirm.").format(name or ""))
	return row


def _finish_leg(t, kind, qty, target):
	entry = _stock_entry(
		kind, t.batch, qty, stock.transit_warehouse(), target, None, outgoing_stock_entry=t.name,
		fdirt_from=t.fdirt_from, fdirt_to=target, ste_detail=t.detail, against_stock_entry=t.name,
	)
	if t.fdirt_hold:
		h = frappe.db.get_value("Stock Hold", t.fdirt_hold, ["hold_type", "reason", "status"], as_dict=True)
		if h:
			_new_hold(t.batch, target, qty, h.hold_type, _("{0} (moved with transfer {1})").format(h.reason, t.name), entry.name)
	return entry


@frappe.whitelist(methods=["POST"])
def confirm_transfer(transfer=None, qty=None, request_id=None):
	"""FR-028: only what the receiving location confirms becomes available there."""
	required({_("Transfer"): transfer, _("Quantity received"): qty})
	t = _transfer(transfer) if not frappe.db.exists("Processed Request", cstr(request_id).strip()) else None
	if t:
		require("confirm_transfer", t.fdirt_to)
		stock.lock()
	else:
		require("confirm_transfer")
	if done := already_done("confirm_transfer", request_id):
		return done
	t = _transfer(transfer)
	if t.discrepancy:
		require("resolve_discrepancy", t.fdirt_to)
		frappe.throw(_("The difference on this transfer is waiting as {0}. Resolve it there.").format(t.discrepancy))
	got = 0.0 if cstr(qty).strip() in ("0", "0.0") else quantity(qty, t.item, _("Quantity received"))
	if got > t.remaining:
		frappe.throw(_("Only {0} is in transit, so {1} can't be confirmed.").format(fmt(t.remaining), fmt(got)))
	name, doctype = t.name, "Stock Entry"
	if got:
		name = _finish_leg(t, "Transfer Received", got, t.fdirt_to).name
	message = _("Confirmed {0} at {1}.").format(fmt(got), t.destination)
	missing = flt(t.remaining - got, 3)
	if missing:
		d = frappe.get_doc({
			"doctype": "Transfer Discrepancy", "transfer": t.name, "batch": t.batch, "item": t.item,
			"from_warehouse": t.fdirt_from, "to_warehouse": t.fdirt_to, "status": "Open", "qty_sent": t.sent,
			"qty_received": flt(t.sent - missing, 3), "qty_missing": missing, "raised_by": frappe.session.user,
		}).insert(ignore_permissions=True)
		if not got:
			name, doctype = d.name, d.doctype
		message += " " + _("{0} is still in transit. A manager has to resolve {1}.").format(fmt(missing), d.name)
	return finish(request_id, doctype, name, message)


@frappe.whitelist(methods=["POST"])
def resolve_discrepancy(discrepancy=None, resolution=None, reason=None, request_id=None):
	"""FR-029."""
	require("resolve_discrepancy")
	required({_("Discrepancy"): discrepancy, _("Resolution"): resolution, _("Reason"): reason})
	d = frappe.get_doc("Transfer Discrepancy", discrepancy)
	if not can("resolve_discrepancy", d.from_warehouse):
		require("resolve_discrepancy", d.to_warehouse)
	if resolution not in ("Arrived Late", "Returned to Source", "Damaged", "Lost"):
		frappe.throw(_("Choose how the difference was resolved."))
	stock.lock()
	if done := already_done("resolve_discrepancy", request_id):
		return done
	d.reload()
	if d.status != "Open":
		frappe.throw(_("{0} is already resolved.").format(d.name))
	t, qty = _transfer(d.transfer), d.qty_missing
	if resolution == "Lost":
		entry = _stock_entry("Lost in Transit", d.batch, qty, stock.transit_warehouse(), None, reason, fdirt_from=d.from_warehouse, fdirt_to=d.to_warehouse)
	elif resolution == "Returned to Source":
		entry = _finish_leg(t, "Transfer Returned", qty, d.from_warehouse)
	else:
		entry = _finish_leg(t, "Transfer Received", qty, d.to_warehouse)
		if resolution == "Damaged":
			_new_hold(d.batch, d.to_warehouse, qty, "Damaged", reason, entry.name)
	d.update({"status": "Resolved", "resolution": resolution, "reason": reason, "resolved_by": frappe.session.user, "resolved_on": now_datetime(), "stock_entry": entry.name})
	d.save(ignore_permissions=True)
	return finish(request_id, d.doctype, d.name, _("{0} is resolved: {1}.").format(d.name, _(resolution)))


# ------------------------------------------------------------------ holds, damage, disposal
def _new_hold(batch, warehouse, qty, hold_type, reason, source=None, whole=False):
	return frappe.get_doc({
		"doctype": "Stock Hold", "batch": batch, "item": frappe.db.get_value("Batch", batch, "item"),
		"warehouse": warehouse, "qty": qty or 0, "whole_location": cint(whole), "hold_type": hold_type, "reason": reason,
		"status": "Active", "raised_by": frappe.session.user, "raised_on": now_datetime(), "source_document": source,
	}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def hold_stock(batch=None, warehouse=None, qty=None, hold_type=None, reason=None, request_id=None):
	"""FR-032, FR-033: the total stays the same; the available quantity goes down. No quantity means all of it."""
	require("hold_stock", warehouse)
	required({_("Batch"): batch, _("Location"): warehouse, _("Type"): hold_type, _("Reason"): reason})
	if hold_type not in ("Quarantined", "Damaged", "Unsafe", "Under Investigation"):
		frappe.throw(_("Choose why the stock is being withheld."))
	b = stock.batch_info(batch)
	whole = not cstr(qty).strip()
	amount = 0 if whole else quantity(qty, b.item)
	warehouse = valid_location(warehouse)
	stock.lock()
	if done := already_done("hold_stock", request_id):
		return done
	p = stock.position(batch, warehouse)
	if p.on_hand <= 0:
		frappe.throw(_("There is no stock of batch {0} at {1}.").format(batch, p.location))
	local = stock.holds([batch], None, [warehouse]).get((batch, warehouse))
	if local and local.whole:
		frappe.throw(_("All of batch {0} at {1} is already held.").format(batch, p.location))
	free = flt(p.on_hand - (local.qty if local else 0), 3)
	if amount > free:
		frappe.throw(_("Only {0} of batch {1} at {2} is not already held.").format(fmt(free), batch, p.location))
	h = _new_hold(batch, warehouse, amount, hold_type, reason, whole=whole)
	return finish(request_id, h.doctype, h.name, _("{0} of batch {1} at {2} is now {3}.").format(
		_("All") if whole else fmt(amount), batch, p.location, _(hold_type).lower()))


@frappe.whitelist(methods=["POST"])
def close_hold(hold=None, outcome=None, reason=None, evidence=None, request_id=None):
	"""FR-035, FR-054: a manager decides what happens to held stock, with a reason and evidence."""
	require("release_hold")
	required({_("Hold"): hold})
	h = frappe.get_doc("Stock Hold", hold)
	require("release_hold", h.warehouse)
	required({_("Outcome"): outcome, _("Reason"): reason, _("Evidence"): evidence})
	if outcome not in ("Release", "Dispose", "Return to Supplier"):
		frappe.throw(_("Choose what to do with the stock."))
	stock.lock()
	if done := already_done("close_hold", request_id):
		return done
	h.reload()
	if h.status != "Active":
		frappe.throw(_("{0} is already closed.").format(h.name))
	b = stock.batch_info(h.batch)
	if outcome == "Release" and stock.is_safety_held(b):
		remember_denial("release_hold", _("{0} is still held").format(h.batch))
		frappe.throw(_("Batch {0} can't be released while {1}.").format(h.batch, stock.batch_block(b)[1]), BlockedStock)
	entry = None
	if outcome != "Release":
		qty = stock.on_hand([h.batch], None, [h.warehouse]).get((h.batch, h.warehouse), 0) if h.whole_location else h.qty
		if qty > 0:
			_make_room(h.batch, h.warehouse, qty)
			entry = _stock_entry("Disposed" if outcome == "Dispose" else "Returned to Supplier", h.batch, qty, h.warehouse, None, reason, fdirt_from=h.warehouse)
	h.update({
		"status": {"Release": "Released", "Dispose": "Disposed", "Return to Supplier": "Returned to Supplier"}[outcome],
		"closed_by": frappe.session.user, "closed_on": now_datetime(), "outcome_reason": reason, "evidence": evidence,
		"stock_entry": entry.name if entry else None,
	})
	h.save(ignore_permissions=True)
	return finish(request_id, h.doctype, h.name, _("{0}: {1}.").format(h.name, _(h.status)))


@frappe.whitelist(methods=["POST"])
def remove_stock(batch=None, warehouse=None, qty=None, outcome=None, reason=None, request_id=None):
	"""Dispose of a held, recalled or expired batch, or send it back. The movement stays in the history (FR-032)."""
	require("remove_stock", warehouse)
	required({_("Batch"): batch, _("Location"): warehouse, _("Quantity"): qty, _("Outcome"): outcome, _("Reason"): reason})
	if outcome not in ("Dispose", "Return to Supplier"):
		frappe.throw(_("Choose what to do with the stock."))
	b = stock.batch_info(batch)
	qty = quantity(qty, b.item)
	stock.lock()
	if done := already_done("remove_stock", request_id):
		return done
	p = stock.position(batch, warehouse)
	if p.status in (stock.AVAILABLE, "In Transit"):
		frappe.throw(_("Batch {0} at {1} is {2}. Withhold it first, then dispose of the held stock.").format(batch, p.location, p.status))
	if _local_holds(batch, warehouse):
		frappe.throw(_("This stock has its own hold record. Decide the outcome there."))
	if qty > p.on_hand:
		frappe.throw(_("{0} has only {1} of batch {2}.").format(p.location, fmt(p.on_hand), batch))
	_make_room(batch, warehouse, qty)
	entry = _stock_entry("Disposed" if outcome == "Dispose" else "Returned to Supplier", batch, qty, warehouse, None, reason, fdirt_from=warehouse)
	return finish(request_id, "Stock Entry", entry.name, _("Recorded: {0} {1} of batch {2} {3}.").format(
		fmt(qty), b.stock_uom, batch, _("disposed of") if outcome == "Dispose" else _("returned to the supplier")))


def _make_room(batch, warehouse, leaving):
	"""Reservations can't outlive the stock behind them. Free the newest ones first."""
	from fdirt import orders

	left = flt(stock.on_hand([batch], None, [warehouse]).get((batch, warehouse), 0) - leaving, 3)
	booked = stock.reserved([batch], None, [warehouse]).get((batch, warehouse), 0)
	if booked > left:
		orders.free_reservations(batch, warehouse, flt(booked - left, 3))


# ------------------------------------------------------------------ adjustments
@frappe.whitelist(methods=["POST"])
def request_adjustment(batch=None, warehouse=None, qty_change=None, reason=None, corrects=None, request_id=None):
	"""FR-030, FR-036: entered by staff, applied only when a manager approves."""
	require("request_adjustment", warehouse)
	required({_("Batch"): batch, _("Location"): warehouse, _("Change"): qty_change, _("Reason"): reason})
	b = stock.batch_info(batch)
	change = quantity(qty_change, b.item, _("Change"), allow_negative=True)
	warehouse = valid_location(warehouse)
	stock.lock()
	if done := already_done("request_adjustment", request_id):
		return done
	_check_adjustment(batch, warehouse, change)
	a = frappe.get_doc({
		"doctype": "Stock Adjustment", "batch": batch, "item": b.item, "warehouse": warehouse, "qty_change": change,
		"adjustment_date": today(), "status": "Pending Approval", "entered_by": frappe.session.user, "reason": reason, "corrects": corrects,
	}).insert(ignore_permissions=True)
	return finish(request_id, a.doctype, a.name, _("{0} is waiting for a manager. Stock has not changed yet.").format(a.name))


def _check_adjustment(batch, warehouse, change):
	have = stock.on_hand([batch], None, [warehouse]).get((batch, warehouse), 0)
	if flt(have + change, 3) < 0:
		frappe.throw(_("{0} has only {1} of batch {2}, so it can't go down by {3}.").format(location_name(warehouse), fmt(have), batch, fmt(-change)))


@frappe.whitelist(methods=["POST"])
def decide_adjustment(adjustment=None, approve=None, note=None, request_id=None):
	require("approve_adjustment")
	required({_("Adjustment"): adjustment})
	a = frappe.get_doc("Stock Adjustment", adjustment)
	require("approve_adjustment", a.warehouse)
	stock.lock()
	if done := already_done("decide_adjustment", request_id):
		return done
	a.reload()
	if a.status != "Pending Approval":
		frappe.throw(_("{0} is already {1}.").format(a.name, _(a.status).lower()))
	approve = cint(approve)
	if not approve:
		required({_("Note"): note})
	a.update({"status": "Approved" if approve else "Rejected", "approved_by": frappe.session.user, "approved_on": now_datetime(), "decision_note": note})
	if approve:
		_check_adjustment(a.batch, a.warehouse, a.qty_change)
		down = a.qty_change < 0
		if down:
			_make_room(a.batch, a.warehouse, -a.qty_change)
		entry = _stock_entry("Adjustment", a.batch, abs(a.qty_change), a.warehouse if down else None, None if down else a.warehouse, a.name, fdirt_to=a.warehouse)
		a.stock_entry = entry.name
	a.save(ignore_permissions=True)
	return finish(request_id, a.doctype, a.name, _("{0} was {1}.").format(a.name, _(a.status).lower()))
