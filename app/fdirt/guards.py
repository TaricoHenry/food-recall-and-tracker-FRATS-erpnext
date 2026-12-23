"""Rules that hold however a record is reached: form, API, import or report."""

import frappe
from frappe import _
from frappe.utils import cstr, getdate, today

from fdirt.access import NotAllowed, assignments, deny, location_name


# ------------------------------------------------------------------ stock
def stock_voucher(doc, method=None):
	"""Purchase Receipts, Stock Entries, Delivery Notes and the like are only written by fdirt.services."""
	if not frappe.flags.fdirt_moving and not frappe.flags.in_migrate:
		deny(_("Stock can only be changed from the Food Recall Tracker screens, so that holds, dates and history are checked."), doc.doctype)


def stock_ledger_entry(doc, method=None):
	if not frappe.flags.fdirt_moving:
		deny(_("Stock can only be changed from the Food Recall Tracker screens."), "stock ledger")


@frappe.whitelist(methods=["POST"])
def use_our_buttons(*args, **kwargs):
	deny(_("Use the buttons on the order instead, so that stock and history stay right."), "order")


def no_cancel(doc, method=None):
	frappe.throw(_("{0} is a completed record, so it can't be cancelled. Record a correction instead: an adjustment, a return or a transfer back.").format(doc.name), NotAllowed)


def keep(doc, method=None):
	frappe.throw(_("{0} is part of the history, so it can't be deleted.").format(doc.name), NotAllowed)


def keep_name(doc, method=None, *args, **kwargs):
	"""FR-005."""
	frappe.throw(_("The identifier {0} never changes. Edit the name shown on the record instead.").format(doc.name), NotAllowed)


def append_only(doc, method=None):
	if not doc.is_new() and not doc.flags.in_insert:
		frappe.throw(_("History can't be changed."), NotAllowed)


def service_only(doc, method=None):
	"""Decision records change through their buttons, which check the rules."""
	if not doc.flags.ignore_permissions:
		deny(_("Use the buttons on the Food Recall Tracker screens to change this."), doc.doctype)


# ------------------------------------------------------------------ products, suppliers, batches
def item_before_insert(doc, method=None):
	"""FR-001, FR-006."""
	doc.item_code = cstr(doc.item_code).strip()
	other = frappe.db.get_value("Item", {"name": doc.item_code}, ["name", "item_name"], as_dict=True) if doc.item_code else None
	if other:
		frappe.throw(
			_("SKU {0} already belongs to {1}. Open it here: {2}").format(other.name, other.item_name, frappe.utils.get_link_to_form("Item", other.name)),
			frappe.DuplicateEntryError, title=_("SKU already in use"))


def item_before_validate(doc, method=None):
	"""Every product is counted in batches. The expiry rule is ours, because ERPNext refuses an undated batch and FR-019 holds it."""
	if doc.is_new():
		doc.item_group = doc.item_group or "Products"
		doc.is_stock_item = doc.has_batch_no = doc.create_new_batch = 1
		doc.has_expiry_date = doc.has_serial_no = 0
		doc.batch_number_series = "BATCH-.####"
	missing = [label for label, value in ((_("SKU"), doc.item_code), (_("Product name"), doc.item_name), (_("Unit of measure"), doc.stock_uom)) if not cstr(value).strip()]
	if missing:
		frappe.throw(_("Missing: {0}").format(", ".join(missing)), frappe.MandatoryError)


def item_validate(doc, method=None):
	if doc.is_new():
		return
	before = doc.get_doc_before_save()
	if before and before.fdirt_expiry_required != doc.fdirt_expiry_required:
		doc.flags.fdirt_refresh_batches = True


def item_on_update(doc, method=None):
	if doc.flags.fdirt_refresh_batches:
		from fdirt.services import refresh_batch

		for name in frappe.get_all("Batch", filters={"item": doc.name}, pluck="name"):
			refresh_batch(name)


def batch_before_validate(doc, method=None):
	from fdirt.services import identity

	if not doc.is_new():
		before = frappe.db.get_value("Batch", doc.name, ["item", "supplier", "fdirt_supplier_batch_code", "expiry_date", "fdirt_best_before"], as_dict=True)
		if (doc.item, cstr(doc.supplier), cstr(doc.fdirt_supplier_batch_code)) != (before.item, cstr(before.supplier), cstr(before.fdirt_supplier_batch_code)):
			frappe.throw(_("A batch keeps its product, supplier and code for good."), NotAllowed)
		dates = lambda d: tuple(getdate(v) if v else None for v in (d.expiry_date, d.fdirt_best_before))
		if dates(doc) != dates(before) and not doc.flags.fdirt_dates_ok:
			deny(_("Only a manager can correct batch dates, using Correct dates."), "correct_dates")
	else:
		if not doc.flags.ignore_permissions:
			deny(_("A batch is created by recording its delivery."), "Batch")
		doc.fdirt_identity = identity(doc.item, doc.supplier, doc.fdirt_supplier_batch_code)
	# ERPNext fills in a manufacturing date and then refuses an earlier expiry date.
	made = getdate(doc.manufacturing_date or today())
	doc.manufacturing_date = min(made, getdate(doc.expiry_date)) if doc.expiry_date else made


def supplier_validate(doc, method=None):
	if not cstr(doc.supplier_name).strip():
		frappe.throw(_("Missing: {0}").format(_("Supplier name")), frappe.MandatoryError)


def warehouse_validate(doc, method=None):
	if doc.disabled and not doc.is_new() and not frappe.db.get_value("Warehouse", doc.name, "disabled"):
		from fdirt import stock

		if sum(stock.on_hand(warehouses=[doc.name]).values()) > 0:
			frappe.throw(_("{0} still has stock. Move it before you close the location.").format(location_name(doc.name)))


# ------------------------------------------------------------------ people
def assignment_validate(doc, method=None):
	if not doc.all_locations and not doc.warehouse:
		frappe.throw(_("Choose a location, or tick All locations."), frappe.MandatoryError)
	if doc.all_locations:
		doc.warehouse = None
	if frappe.db.exists("Location Assignment", {"user": doc.user, "role": doc.role, "warehouse": doc.warehouse or ("is", "not set"), "name": ("!=", doc.name)}):
		frappe.throw(_("{0} already has this role there.").format(doc.user))
	doc.full_name = frappe.db.get_value("User", doc.user, "full_name")


def assignment_changed(doc, method=None):
	"""Keep the user's ERPNext roles in step with their assignments."""
	from fdirt.access import ADMIN, ROLES

	users = {doc.user}
	if before := doc.get_doc_before_save():
		users.add(before.user)
	for name in users:
		roles = {r.role for r in assignments(name) if not (method == "on_trash" and r.role == doc.role and _last(doc))}
		if ADMIN in roles:
			roles.add("System Manager")
		user = frappe.get_doc("User", name)
		current = {r.role for r in user.roles}
		managed = {*ROLES, "System Manager"}
		if (current & managed) != roles and name != "Administrator":
			user.set("roles", [{"role": r} for r in sorted((current - managed) | roles)])
			user.flags.ignore_permissions = True
			user.save()


def _last(doc):
	return not frappe.db.exists("Location Assignment", {"user": doc.user, "role": doc.role, "name": ("!=", doc.name)})
