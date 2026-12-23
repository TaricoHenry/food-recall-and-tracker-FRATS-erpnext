"""Flag, hold, decide, reverse, trace and report on a batch."""

import json

import frappe
from frappe import _
from frappe.utils import cint, cstr, flt, format_datetime, formatdate, get_datetime, now_datetime

from fdirt import orders, stock
from fdirt.access import MANAGER, can, can_see_contacts, can_see_customers, hide_customers, location_name, require
from fdirt.services import already_done, finish, refresh_batch, required, valid_location
from fdirt.stock import fmt


# ------------------------------------------------------------------ flag and hold
def _tell_screens():
	"""Open dashboards and stock screens fetch again, so nobody works from a list made before the recall. Carries no data."""
	frappe.publish_realtime("fdirt_recall", after_commit=True)


@frappe.whitelist(methods=["POST"])
def flag_batch(batch=None, warehouse=None, reason=None, request_id=None):
	"""FR-065 to FR-070. Any staff member may do this; the hold starts at once."""
	require("flag")
	required({_("Batch"): batch, _("Location"): warehouse, _("Reason"): reason})
	b = stock.batch_info(batch)
	warehouse = valid_location(warehouse)
	stock.lock()
	if done := already_done("flag", request_id):
		return done
	b = stock.batch_info(batch)
	if b.issue:
		frappe.throw(_("Batch {0} is already held under {1}. Add what you know to that issue.").format(batch, b.issue))
	issue = frappe.get_doc({
		"doctype": "Batch Issue", "batch": batch, "supplier_batch_code": b.code, "item": b.item, "item_name": b.item_name,
		"supplier": b.supplier, "status": "Suspected", "hold_status": "Pending Attention", "warehouse": warehouse,
		"reason": reason, "raised_by": frappe.session.user, "raised_on": now_datetime(), "request_id": request_id,
	}).insert(ignore_permissions=True)
	# From here on the batch is blocked everywhere, whatever happens below.
	_apply_holds(issue)
	refresh_batch(batch)
	orders.refresh_orders_for(batch)
	_tell_managers(issue)
	if issue.hold_status == "Held Everywhere":
		message = _("Batch {0} is on hold at every location. A manager has to review {1}.").format(batch, issue.name)
	else:
		message = _("{0} was saved and dispatch is blocked, but the hold could not be applied at every location. It is marked Pending Attention.").format(issue.name)
	_tell_screens()
	return finish(request_id, issue.doctype, issue.name, message, hold_status=issue.hold_status)


def hold_location(issue, warehouse, qty):
	"""Withhold the batch at one location. Separate so that one failure doesn't stop the others."""
	if stock.position(issue.batch, warehouse).available:
		frappe.throw(_("Stock at {0} is still available.").format(location_name(warehouse)))


def _apply_holds(issue):
	issue.set("locations", [])
	failed = False
	for (_batch, warehouse), qty in sorted(stock.on_hand([issue.batch]).items()):
		if qty <= 0:
			continue
		row = {"warehouse": warehouse, "qty": qty, "hold_status": "Held", "detail": ""}
		frappe.db.savepoint("fdirt_hold")
		try:
			hold_location(issue, warehouse, qty)
		except Exception as e:
			frappe.db.rollback(save_point="fdirt_hold")
			frappe.clear_messages()
			row.update(hold_status="Failed", detail=cstr(e)[:500] or e.__class__.__name__)
			failed = True
		issue.append("locations", row)
	issue.hold_status = "Pending Attention" if failed else "Held Everywhere"
	issue.save(ignore_permissions=True)


def _tell_managers(issue):
	users = set(frappe.get_all("Location Assignment", filters={"role": MANAGER}, pluck="user")) - {frappe.session.user}
	for user in users:
		frappe.get_doc({
			"doctype": "Notification Log", "for_user": user, "from_user": frappe.session.user, "type": "Alert",
			"document_type": issue.doctype, "document_name": issue.name,
			"subject": _("Batch {0} was flagged at {1} and needs your review").format(issue.batch, location_name(issue.warehouse)),
		}).insert(ignore_permissions=True)


@frappe.whitelist(methods=["POST"])
def decide_issue(issue=None, decision=None, reason=None, warehouse=None, evidence=None, request_id=None):
	"""FR-068, FR-070, FR-092: a manager confirms the recall or clears the batch. Clearing it needs evidence (FR-035)."""
	require("decide_recall")
	required({_("Issue"): issue, _("Decision"): decision, _("Reason"): reason})
	doc = frappe.get_doc("Batch Issue", issue)
	if decision not in ("Confirm Recall", "Clear"):
		frappe.throw(_("Choose to confirm the recall or clear the batch."))
	if decision == "Clear":
		required({_("Evidence that the batch is safe"): evidence})
	stock.lock()
	if done := already_done("decide_issue", request_id):
		return done
	doc.reload()
	if doc.status not in ("Suspected", "Pending Attention"):
		frappe.throw(_("{0} is already {1}.").format(doc.name, _(doc.status)))
	doc.update({
		"decision": decision, "decision_reason": reason, "evidence": evidence, "decided_by": frappe.session.user, "decided_on": now_datetime(),
		"decision_location": valid_location(warehouse) if warehouse else doc.warehouse,
	})
	if decision == "Clear":
		doc.status, doc.hold_status = "Cleared", "Lifted"
		doc.save(ignore_permissions=True)
		message = _("Batch {0} was cleared. {1}").format(doc.batch, _after_lift(doc.batch))
	else:
		_apply_holds(doc)
		doc.status = "Confirmed Recall" if doc.hold_status == "Held Everywhere" else "Pending Attention"
		doc.save(ignore_permissions=True)
		message = (
			_("The recall of batch {0} is confirmed. It can't be dispatched or moved.").format(doc.batch)
			if doc.status == "Confirmed Recall"
			else _("The recall is NOT complete: the hold failed at one or more locations. {0} is marked Pending Attention.").format(doc.name)
		)
	refresh_batch(doc.batch)
	orders.refresh_orders_for(doc.batch)
	_tell_screens()
	return finish(request_id, doc.doctype, doc.name, message, status=doc.status)


def _after_lift(batch):
	block = stock.batch_block(stock.batch_info(batch))
	return _("It still can't be dispatched because {0}.").format(block[1]) if block else _("It can be dispatched again, except stock held at one location.")


@frappe.whitelist(methods=["POST"])
def reverse_recall(issue=None, review=None, reason=None, request_id=None):
	"""FR-071: the original recall stays, and the reversal is its own record."""
	require("reverse_recall")
	required({_("Recall"): issue})
	required({_("Review of the affected stock"): review, _("Reason"): reason})
	doc = frappe.get_doc("Batch Issue", issue)
	stock.lock()
	if done := already_done("reverse_recall", request_id):
		return done
	doc.reload()
	if doc.status != "Confirmed Recall":
		frappe.throw(_("Only a confirmed recall can be reversed. {0} is {1}.").format(doc.name, _(doc.status)))
	reversal = frappe.get_doc({
		"doctype": "Recall Reversal", "batch_issue": doc.name, "batch": doc.batch, "reversed_by": frappe.session.user,
		"reversed_on": now_datetime(), "review": review, "reason": reason,
	}).insert(ignore_permissions=True)
	doc.status, doc.hold_status = "Reversed", "Lifted"
	doc.save(ignore_permissions=True)
	refresh_batch(doc.batch)
	orders.refresh_orders_for(doc.batch)
	_tell_screens()
	return finish(request_id, reversal.doctype, reversal.name, _("The recall was reversed as {0}. {1}").format(reversal.name, _after_lift(doc.batch)))


# ------------------------------------------------------------------ search and trace
@frappe.whitelist()
def search_batches(text=None, limit=50):
	"""FR-072: by supplier, product, SKU, printed code or batch number."""
	require("trace")
	like = "%" + cstr(text).strip().replace("\\", "\\\\").replace("%", r"\%").replace("_", r"\_") + "%"
	rows = frappe.db.sql(
		stock.BATCH_SQL + """ where b.name like %(q)s or b.fdirt_supplier_batch_code like %(q)s or b.item like %(q)s
			or i.item_name like %(q)s or b.supplier like %(q)s or s.supplier_name like %(q)s
		order by b.creation desc limit %(limit)s""",
		{"q": like, "limit": min(cint(limit) or 50, 200)},
		as_dict=True,
	)
	totals = {}
	for (batch, _w), qty in (stock.on_hand([r.name for r in rows]) if rows else {}).items():
		totals[batch] = totals.get(batch, 0) + qty
	for r in rows:
		block = stock.batch_block(r)
		r.update(status=block[0] if block else stock.AVAILABLE, on_hand=flt(totals.get(r.name), 3))
	return rows


def gather(batch):
	"""Everything recorded about a batch, with a list of what is missing."""
	b = stock.batch_info(batch)
	block = stock.batch_block(b)
	places = stock.positions([batch])
	history = stock.movements(batch)
	receipts = frappe.db.sql(
		"""select pr.name, pr.supplier_delivery_note as reference, pr.posting_date as received, i.qty, i.warehouse,
			pr.fdirt_expected_qty as expected, pr.fdirt_difference as difference, pr.owner as user
		from `tabPurchase Receipt Item` i join `tabPurchase Receipt` pr on pr.name = i.parent
		where pr.docstatus = 1 and i.batch_no = %s order by pr.posting_date, pr.creation""", batch, as_dict=True)
	supplied = frappe.db.sql(
		"""select dn.name as dispatch, dn.customer, dn.customer_name, i.against_sales_order as `order`, i.qty, i.warehouse,
			dn.posting_date as dispatched_on, so.fdirt_status as order_status, i.name as line, dn.owner as user,
			(select -sum(ri.qty) from `tabDelivery Note Item` ri join `tabDelivery Note` rd on rd.name = ri.parent
				where rd.docstatus = 1 and rd.is_return = 1 and ri.dn_detail = i.name) as returned
		from `tabDelivery Note Item` i join `tabDelivery Note` dn on dn.name = i.parent
		left join `tabSales Order` so on so.name = i.against_sales_order
		where dn.docstatus = 1 and dn.is_return = 0 and i.batch_no = %s order by dn.posting_date, dn.creation""", batch, as_dict=True)
	waiting = {}
	for r in orders.open_reservations(batch=batch):
		row = waiting.setdefault((r.order, r.warehouse), frappe._dict(order=r.order, warehouse=r.warehouse, qty=0.0))
		row.qty = flt(row.qty + r.qty, 3)
	details = {}
	if waiting:
		for o in frappe.get_all("Sales Order", filters={"name": ("in", [k[0] for k in waiting])}, fields=["name", "customer", "customer_name", "fdirt_status", "delivery_date"]):
			details[o.name] = o
	outstanding = []
	for row in waiting.values():
		o = details[row.order]
		row.update(customer=o.customer, customer_name=o.customer_name, order_status=o.fdirt_status, delivery_date=o.delivery_date, reallocate=bool(block))
		outstanding.append(row)
	issues = frappe.get_all("Batch Issue", filters={"batch": batch}, order_by="creation",
		fields=["name", "status", "hold_status", "warehouse", "reason", "raised_by", "raised_on", "decision", "decided_by", "decided_on", "decision_reason", "decision_location", "evidence"])
	reversals = frappe.get_all("Recall Reversal", filters={"batch": batch}, order_by="creation", fields=["name", "batch_issue", "reversed_by", "reversed_on", "review", "reason"])
	notes = frappe.get_all("Investigation Note", filters={"batch": batch, "archived": 0}, order_by="creation", fields=["name", "note", "noted_by", "noted_on"])
	local = frappe.get_all("Stock Hold", filters={"batch": batch}, order_by="creation", fields=["name", "warehouse", "qty", "whole_location", "hold_type", "status", "reason", "raised_by", "outcome_reason"])
	users = stock.user_names({u for rows in (receipts, supplied) for u in [x.user for x in rows]} | {x.raised_by for x in issues + local} | {x.decided_by for x in issues} | {x.noted_by for x in notes} | {x.reversed_by for x in reversals})
	for rows in (places, receipts, supplied, outstanding, issues, local):
		for x in rows:
			x.location = location_name(x.warehouse) if x.warehouse else ""
			for f in ("user", "raised_by", "decided_by"):
				if x.get(f):
					x[f + "_name"] = users.get(x[f], x[f])
	for x in issues:
		x.decision_location_name = location_name(x.decision_location) if x.decision_location else ""
	for x in notes:
		x.noted_by_name = users.get(x.noted_by, x.noted_by)
	for x in reversals:
		x.reversed_by_name = users.get(x.reversed_by, x.reversed_by)
	return frappe._dict(
		batch=frappe._dict(b, status=block[0] if block else stock.AVAILABLE, why=block[1] if block else ""),
		locations=[_pick(p, "warehouse location on_hand held reserved available status why") for p in places],
		movements=[_pick(m, "happened_on kind qty origin destination reference voucher_type voucher_no user_name") for m in history],
		receipts=receipts, supplied=supplied, outstanding=outstanding, issues=issues, reversals=reversals, notes=notes, holds=local,
		total_on_hand=flt(sum(p.on_hand for p in places), 3), total_supplied=flt(sum(x.qty for x in supplied), 3),
		customers=len({x.customer for x in supplied}), missing=_missing(b, places, history, receipts, supplied),
	)


def _pick(row, fields):
	return frappe._dict({f: row.get(f) for f in fields.split()})


def _missing(b, places, history, receipts, supplied):
	"""FR-086: say what isn't recorded, and never read a gap as "nobody was affected"."""
	missing = []
	if not b.supplier or not b.supplier_name:
		missing.append(_("Supplier: no supplier is recorded for this batch."))
	if not b.item_name:
		missing.append(_("Product: the product record is missing."))
	if not cstr(b.code).strip():
		missing.append(_("Batch: the supplier batch code is missing."))
	if b.expiry_required and not b.expiry_date:
		missing.append(_("Batch: the expiry date is missing."))
	moved = {m.voucher_no for m in history}
	unlinked = stock.unexplained(b.name)
	if unlinked:
		missing.append(_("Movement history: stock is recorded at {0} with no movement to explain it.").format(", ".join(sorted({location_name(r.warehouse) for r in unlinked}))))
	elif (places or supplied) and not history:
		missing.append(_("Movement history: no movements are recorded for this batch."))
	if [x for x in supplied if x.dispatch not in moved]:
		missing.append(_("Movement history: a dispatch has no matching stock movement."))
	if not receipts:
		missing.append(_("Receipts: no delivery from the supplier is recorded."))
	if [x for x in supplied if not x.order or not x.order_status]:
		missing.append(_("Orders: a dispatch isn't linked to a customer order."))
	if [x for x in supplied if not x.customer_name]:
		missing.append(_("Customers: a dispatch has no customer."))
	return missing


@frappe.whitelist()
def trace(batch=None):
	"""FR-073 to FR-078, both directions."""
	require("trace")
	data = gather(batch)
	contacts = _contacts({x.customer for x in data.supplied} | {x.customer for x in data.outstanding}) if can_see_contacts() else {}
	for x in (*data.supplied, *data.outstanding):
		x.phone = contacts.get(x.customer, "")
	if not can_see_customers():
		for rows in (data.supplied, data.outstanding, data.movements):
			hide_customers(rows)
	data.can = {a: can(a) for a in ("flag", "decide_recall", "reverse_recall", "note", "report", "archive", "release_hold", "remove_stock", "correct_dates", "hold_stock")}
	data.sees_contacts = can_see_contacts()
	return data


def _contacts(customers):
	if not customers:
		return {}
	return {c.name: " · ".join(filter(None, (c.fdirt_contact_name, c.fdirt_phone))) for c in frappe.get_all("Customer", filters={"name": ("in", list(customers))}, fields=["name", "fdirt_contact_name", "fdirt_phone"])}


@frappe.whitelist(methods=["POST"])
def add_note(batch=None, note=None, report=None):
	"""FR-077. A note made while reviewing a draft report also goes into that draft (UC-08)."""
	require("note")
	draft = frappe.get_doc("Recall Report", report) if report else None
	batch = draft.batch if draft else batch
	required({_("Batch"): batch, _("Note"): note})
	stock.batch_info(batch)
	if draft and (draft.status != "Draft" or draft.archived):
		frappe.throw(_("{0} is finished, so notes can't be added to it. Make a new report.").format(draft.name))
	doc = frappe.get_doc({"doctype": "Investigation Note", "batch": batch, "note": note, "noted_by": frappe.session.user, "noted_on": now_datetime()}).insert(ignore_permissions=True)
	if draft:
		data = json.loads(draft.snapshot)
		who = stock.user_names({doc.noted_by}).get(doc.noted_by, doc.noted_by)
		data["notes"].append({"name": doc.name, "note": note, "noted_by": doc.noted_by, "noted_by_name": who, "noted_on": str(doc.noted_on)})
		draft.snapshot = frappe.as_json(data)
		draft.save(ignore_permissions=True)
	return {"name": doc.name, "message": _("Note saved.")}


@frappe.whitelist(methods=["POST"])
def archive(doctype=None, name=None):
	"""NFR-S5: "deleting" a note or report hides it. Administrators and managers can still open it."""
	require("archive")
	if doctype not in ("Investigation Note", "Recall Report"):
		frappe.throw(_("Only notes and recall reports can be archived."))
	doc = frappe.get_doc(doctype, name)
	doc.update({"archived": 1, "archived_by": frappe.session.user, "archived_on": now_datetime()})
	doc.save(ignore_permissions=True)
	return {"message": _("{0} was archived. It is kept in the system.").format(name)}


# ------------------------------------------------------------------ recall report
@frappe.whitelist(methods=["POST"])
def generate_report(batch=None):
	"""FR-079 to FR-081, FR-085, FR-086. Saved as a draft for review."""
	require("report")
	required({_("Batch"): batch})
	data = gather(batch)
	doc = frappe.get_doc({
		"doctype": "Recall Report", "batch": batch, "batch_issue": data.batch.issue, "status": "Draft",
		"completeness": "Incomplete" if data.missing else "Complete", "missing_sections": "\n".join(data.missing),
		"generated_by": frappe.session.user, "generated_on": now_datetime(),
		"criteria": _("Supplier: {0}; product: {1}; batch code: {2}; batch: {3}").format(data.batch.supplier_name, data.batch.item, data.batch.code, batch),
		"snapshot": frappe.as_json(data),
	}).insert(ignore_permissions=True)
	return {"name": doc.name, "completeness": doc.completeness, "message": _("Draft report {0} is ready to review.").format(doc.name)}


def _fingerprint(data):
	"""The facts that have to match the live records before a report is confirmed."""
	data = json.loads(frappe.as_json(data))
	return {
		"status": data["batch"]["status"],
		"stock": sorted((x["warehouse"], flt(x["on_hand"], 3), x["status"]) for x in data["locations"]),
		"movements": sorted((x["voucher_no"], x["kind"], flt(x["qty"], 3)) for x in data["movements"]),
		"supplied": sorted((x["dispatch"], cstr(x["order"]), flt(x["qty"], 3), flt(x["returned"], 3)) for x in data["supplied"]),
		"outstanding": sorted((x["order"], x["warehouse"], flt(x["qty"], 3)) for x in data["outstanding"]),
		"missing": data["missing"],
	}


@frappe.whitelist(methods=["POST"])
def confirm_report(report=None):
	require("report")
	doc = frappe.get_doc("Recall Report", report)
	if doc.status == "Confirmed":
		frappe.throw(_("{0} is already confirmed.").format(doc.name))
	if doc.archived:
		frappe.throw(_("{0} is archived.").format(doc.name))
	then, now = _fingerprint(json.loads(doc.snapshot)), _fingerprint(gather(doc.batch))
	changed = [k for k in now if json.dumps(then.get(k)) != json.dumps(now[k])]
	if changed:
		frappe.throw(_("The records changed after this draft was made ({0}). Generate a new report, then confirm it.").format(", ".join(changed)))
	doc.update({"status": "Confirmed", "confirmed_by": frappe.session.user, "confirmed_on": now_datetime()})
	doc.save(ignore_permissions=True)
	return {"message": _("{0} is confirmed.").format(doc.name)}


def report_html(doc, for_pdf=False):
	data = frappe._dict(json.loads(doc.snapshot))
	for key in ("batch",):
		data[key] = frappe._dict(data[key])
	return frappe.render_template("fdirt/templates/recall_report.html", {
		"doc": doc, "d": data, "for_pdf": for_pdf, "fmt": fmt, "day": lambda v: formatdate(v) if v else "", "moment": lambda v: format_datetime(get_datetime(v), "d MMM yyyy, HH:mm") if v else "",
		"users": stock.user_names({doc.generated_by, doc.confirmed_by}), "company": frappe.db.get_value("Company", stock.company(), "company_name"),
	})


@frappe.whitelist()
def view_report(report=None):
	require("view_report")
	return report_html(frappe.get_doc("Recall Report", report))


@frappe.whitelist()
def export_report_pdf(report=None):
	"""FR-082, FR-087: a file is only sent when it is a complete PDF."""
	require("view_report")
	doc = frappe.get_doc("Recall Report", report)
	try:
		content = make_pdf(report_html(doc, for_pdf=True))
		if not content or not content.startswith(b"%PDF") or b"%%EOF" not in content[-1024:]:
			raise ValueError("The PDF is not complete")
	except Exception:
		frappe.log_error(title=f"PDF export of {doc.name} failed")
		frappe.throw(_("The PDF of {0} could not be made, so nothing was saved. The report itself is unchanged. Please try again.").format(doc.name), title=_("Export failed"))
	frappe.local.response.filename = f"{doc.name}-{doc.batch}.pdf"
	frappe.local.response.filecontent = content
	frappe.local.response.type = "pdf"


def make_pdf(html):
	from frappe.utils.pdf import get_pdf

	return get_pdf(html, {"page-size": "A4", "orientation": "Portrait", "margin-top": "14mm", "margin-bottom": "14mm", "margin-left": "12mm", "margin-right": "12mm"})
