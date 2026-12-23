"""The system history (FR-094 to FR-096).

Entries are written in the same transaction as the change, so a change without its
history can't be saved. Python and database triggers both refuse edits and deletes.
"""

import json

import frappe
from frappe import _
from frappe.utils import cstr, now_datetime

from fdirt.access import ADMIN, MANAGER, permitted_locations

SKIP = {"modified", "modified_by", "creation", "owner", "idx", "docstatus", "snapshot", "fdirt_identity", "password", "new_password", "api_secret", "api_key", "reset_password_key", "last_active", "last_login", "last_ip"}
# Products, suppliers, customers and batches belong to every location, so every manager sees them. Accounts do not.
PEOPLE = ("User", "Location Assignment")
VERBS = {"after_insert": "Created", "on_submit": "Confirmed", "on_cancel": "Cancelled", "on_trash": "Deleted", "on_update": "Changed", "on_update_after_submit": "Changed"}


def record(doc, method=None):
	"""Called for every tracked record; see hooks.doc_events."""
	if frappe.flags.in_install or frappe.flags.in_migrate or (doc.doctype == "User" and doc.name == "Guest"):
		return
	action, changes = VERBS[method], []
	if method in ("on_update", "on_update_after_submit"):
		before = doc.get_doc_before_save()
		if not before or before.docstatus != doc.docstatus:
			return
		changes = _changes(before, doc)
		if not changes:
			return
	log(action, doc, changes)


def _changes(before, after):
	from frappe.core.doctype.version.version import get_diff

	diff = get_diff(before, after) or {}
	out = [[_label(after, f), _text(old), _text(new)] for f, old, new in diff.get("changed", []) if f not in SKIP]
	for table, idx, _name, cells in diff.get("row_changed", []):
		out += [[f"{_label(after, table)} {idx + 1}: {f}", _text(old), _text(new)] for f, old, new in cells if f not in SKIP]
	for word, key in (("added", "added"), ("removed", "removed")):
		for table, row in diff.get(key, []):
			what = row.get("item_code") or row.get("role") or row.get("warehouse") or row.get("name")
			out.append([f"{_label(after, table)} {word}", "" if key == "added" else _text(what), _text(what) if key == "added" else ""])
	return out


def _label(doc, fieldname):
	return doc.meta.get_label(fieldname) or fieldname


def _text(value):
	return "" if value is None else cstr(value)


def log(action, doc, changes=None, summary=None):
	entry = frappe.get_doc({
		"doctype": "Audit Entry", "happened_on": now_datetime(), "user": frappe.session.user, "action": action,
		"reference_doctype": doc.doctype, "reference_name": doc.name, "warehouse": location_of(doc),
		"summary": summary or describe(doc), "changes": json.dumps(changes or [], ensure_ascii=False),
	})
	entry.flags.ignore_links = True
	entry.insert(ignore_permissions=True)


def location_of(doc):
	for field in ("warehouse", "set_warehouse", "fdirt_from", "to_warehouse", "from_warehouse"):
		if doc.get(field):
			return doc.get(field)
	if doc.doctype == "Warehouse":
		return doc.name
	for row in doc.get("items") or []:
		for field in ("warehouse", "s_warehouse", "t_warehouse"):
			if row.get(field):
				return row.get(field)
	return None


def describe(doc):
	if doc.doctype in ("Purchase Receipt", "Delivery Note", "Stock Entry", "Sales Order"):
		party = doc.get("supplier_name") or doc.get("customer_name") or doc.get("fdirt_kind") or ""
		lines = "; ".join(f"{r.get('batch_no') or r.item_code} × {frappe.utils.flt(r.qty):g}" for r in doc.items[:20])
		return f"{party}: {lines}" if party else lines
	if doc.doctype in ("Stock Adjustment", "Stock Hold", "Batch Issue", "Transfer Discrepancy", "Recall Reversal"):
		return " · ".join(filter(None, (doc.get("batch"), doc.get("status"), doc.get("reason"))))
	return doc.get(doc.meta.get_title_field()) or doc.name


# ------------------------------------------------------------------ who can read it
def query_conditions(user=None):
	places = permitted_locations((MANAGER, ADMIN), user)
	if places is None:
		return ""
	if not places:
		return "1 = 0"
	here = ", ".join(frappe.db.escape(p) for p in sorted(places))
	people = ", ".join(frappe.db.escape(d) for d in PEOPLE)
	return f"(`tabAudit Entry`.warehouse in ({here}) or (ifnull(`tabAudit Entry`.warehouse, '') = '' and `tabAudit Entry`.reference_doctype not in ({people})))"


def has_permission(doc, ptype=None, user=None, **_kwargs):
	if ptype and ptype not in ("read", "select", "report", "export", "print", "email"):
		return False
	places = permitted_locations((MANAGER, ADMIN), user)
	return places is None or (doc.warehouse in places if doc.warehouse else bool(places) and doc.reference_doctype not in PEOPLE)


# ------------------------------------------------------------------ refused requests
def before_request():
	frappe.local.fdirt_denied = None


def after_request(response=None, request=None):
	"""NFR-SEC3: the refused request was rolled back, so note it in a transaction of its own."""
	denied = getattr(frappe.local, "fdirt_denied", None)
	status = getattr(response, "status_code", 200)
	path = getattr(request, "path", "") or ""
	if not denied and status != 403 or status < 400:
		return
	if not denied and not path.startswith(("/api", "/app", "/desk")):
		return
	denied = denied or {"action": path, "message": _("Not permitted")}
	frappe.get_doc({
		"doctype": "Denied Request", "happened_on": now_datetime(), "user": frappe.session.user or "Guest",
		"action": cstr(denied["action"])[:140], "message": cstr(denied["message"])[:1000], "address": path[:140],
	}).insert(ignore_permissions=True)
	frappe.db.commit()
