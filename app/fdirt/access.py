"""Who may do what, and where.

Every action that changes data calls `require()` first. A user gets a role at a
location through a Location Assignment record (FR-088).
"""

import frappe
from frappe import _

WAREHOUSE = "GFD Warehouse Staff"
ORDERS = "GFD Order Staff"
RECALL = "GFD Recall Officer"
MANAGER = "GFD Manager"
EXECUTIVE = "GFD Executive"
ADMIN = "GFD Administrator"
EDITOR = "GFD Record Editor"

STAFF = (WAREHOUSE, ORDERS, RECALL, MANAGER, ADMIN)
EVERYONE = (*STAFF, EXECUTIVE)
ROLES = (*EVERYONE, EDITOR)

# action: (roles, words used when it is refused)
ACTIONS = {
	"receive": ((WAREHOUSE, MANAGER), "record a delivery"),
	"transfer": ((WAREHOUSE, MANAGER), "transfer stock"),
	"confirm_transfer": ((WAREHOUSE, MANAGER), "confirm a transfer"),
	"request_adjustment": ((WAREHOUSE, MANAGER), "enter a stock adjustment"),
	"hold_stock": ((WAREHOUSE, MANAGER), "withhold stock"),
	"dispatch": ((ORDERS, MANAGER), "dispatch an order"),
	"order": ((ORDERS, MANAGER), "change customer orders"),
	"return": ((ORDERS, WAREHOUSE, MANAGER), "record a customer return"),
	"flag": (STAFF, "flag a batch"),
	"trace": (STAFF, "trace a batch"),
	"view_stock": (EVERYONE, "view stock"),
	"dashboard": (EVERYONE, "view the dashboard"),
	"note": ((RECALL, MANAGER), "record investigation notes"),
	"report": ((RECALL, MANAGER), "generate a recall report"),
	"view_report": ((RECALL, MANAGER, ADMIN, EXECUTIVE), "view recall reports"),
	"archive": ((RECALL, MANAGER, ADMIN), "archive recall records"),
	# Manager decisions (FR-029, FR-030, FR-034, FR-035, FR-071, FR-092)
	"approve_adjustment": ((MANAGER,), "approve a stock adjustment"),
	"resolve_discrepancy": ((MANAGER,), "resolve a transfer discrepancy"),
	"release_hold": ((MANAGER,), "release held stock"),
	"remove_stock": ((MANAGER,), "dispose of stock or return it to the supplier"),
	"move_held": ((MANAGER,), "move held stock"),
	"decide_recall": ((MANAGER,), "decide a recall"),
	"reverse_recall": ((MANAGER,), "reverse a recall"),
	"correct_dates": ((MANAGER,), "correct batch dates"),
}

CONTACT_ROLES = (ORDERS, RECALL, MANAGER, ADMIN)


class NotAllowed(frappe.PermissionError):
	pass


def assignments(user=None):
	user = user or frappe.session.user
	return frappe.get_all(
		"Location Assignment",
		filters={"user": user},
		fields=["role", "all_locations", "warehouse"],
	)


def is_superuser(user=None):
	return (user or frappe.session.user) == "Administrator"


def can(action, warehouse=None, user=None):
	if is_superuser(user):
		return True
	roles, _words = ACTIONS[action]
	for row in assignments(user):
		if row.role in roles and (row.all_locations or not warehouse or row.warehouse == warehouse):
			return True
	return False


def require(action, warehouse=None):
	if can(action, warehouse):
		return
	words = _(ACTIONS[action][1])
	if warehouse and can(action):
		message = _("You are not allowed to {0} at {1}. You are not assigned to that location.").format(
			words, location_name(warehouse)
		)
	else:
		message = _("You are not allowed to {0}. Ask a manager if you need this done.").format(words)
	deny(message, action)


def deny(message, action=None):
	"""Refuse, and leave a note for the denied-request log (NFR-SEC3)."""
	remember_denial(action, message)
	frappe.throw(message, NotAllowed, title=_("Not allowed"))


def remember_denial(action, message):
	frappe.local.fdirt_denied = {"action": action, "message": message}


def permitted_locations(roles=None, user=None):
	"""None means every location."""
	user = user or frappe.session.user
	if is_superuser(user):
		return None
	names = set()
	for row in assignments(user):
		if roles and row.role not in roles:
			continue
		if row.all_locations:
			return None
		names.add(row.warehouse)
	return names


def can_see_contacts(user=None):
	return is_superuser(user) or bool(set(frappe.get_roles(user)) & set(CONTACT_ROLES))


def can_see_customers():
	return is_superuser() or bool(frappe.has_permission("Customer", "read"))


def hide_customers(rows):
	"""FR-091: warehouse staff see that a customer was supplied, but not which one."""
	for r in rows:
		if r.get("customer_name"):
			r["customer_name"] = _("Hidden")
		if r.get("customer"):
			r["customer"] = _("Hidden")
		if r.get("kind") == "Dispatch":
			r["destination"] = _("Customer")
		elif r.get("kind") == "Customer Return":
			r["origin"] = _("Customer")
	return rows


def location_name(warehouse):
	return frappe.get_cached_value("Warehouse", warehouse, "warehouse_name") or warehouse
