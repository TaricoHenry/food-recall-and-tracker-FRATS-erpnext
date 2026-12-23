"""Prepares ERPNext for the tracker. Runs on install and on every migrate; safe to repeat."""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
from frappe.custom.doctype.property_setter.property_setter import make_property_setter
from frappe.permissions import add_permission, update_permission_property

from fdirt.access import ADMIN, EDITOR, EXECUTIVE, MANAGER, ORDERS, RECALL, ROLES, WAREHOUSE

COMPANY, ABBR = "Guyana Food Distributors", "GFD"
LOCATIONS = ("Georgetown", "Linden", "New Amsterdam", "Berbice")


def run():
	roles()
	fields()
	if not frappe.db.exists("Company", COMPANY):
		company()
	settings()
	uoms()
	locations()
	permissions()
	forms()
	triggers()
	frappe.clear_cache()
	frappe.db.commit()


def roles():
	for role in ROLES:
		if not frappe.db.exists("Role", role):
			frappe.get_doc({"doctype": "Role", "role_name": role, "desk_access": 1}).insert(ignore_permissions=True)


def fields():
	ro = {"read_only": 1, "no_copy": 1}
	contact = {"permlevel": 1}
	create_custom_fields(
		{
			"Item": [
				dict(fieldname="fdirt_expiry_required", label="Expiry date required", fieldtype="Check", insert_after="stock_uom", in_list_view=1, description="A batch received without an expiry date is held until a manager corrects it."),
				dict(fieldname="fdirt_storage_notes", label="Storage notes", fieldtype="Small Text", insert_after="fdirt_expiry_required"),
			],
			"Supplier": [
				dict(fieldname="fdirt_contact_name", label="Contact person", fieldtype="Data", insert_after="supplier_name"),
				dict(fieldname="fdirt_phone", label="Phone", fieldtype="Data", insert_after="fdirt_contact_name"),
				dict(fieldname="fdirt_email", label="Email", fieldtype="Data", options="Email", insert_after="fdirt_phone"),
				dict(fieldname="fdirt_address", label="Address", fieldtype="Small Text", insert_after="fdirt_email"),
			],
			"Customer": [
				dict(fieldname="fdirt_contact_name", label="Contact person", fieldtype="Data", insert_after="customer_name", **contact),
				dict(fieldname="fdirt_phone", label="Phone", fieldtype="Data", insert_after="fdirt_contact_name", **contact),
				dict(fieldname="fdirt_email", label="Email", fieldtype="Data", options="Email", insert_after="fdirt_phone", **contact),
				dict(fieldname="fdirt_address", label="Delivery address", fieldtype="Small Text", insert_after="fdirt_email", **contact),
			],
			"Warehouse": [
				dict(fieldname="fdirt_location", label="GFD location", fieldtype="Check", insert_after="warehouse_name", default="1", description="Can receive stock and supply orders."),
			],
			"Batch": [
				dict(fieldname="fdirt_supplier_batch_code", label="Supplier batch code", fieldtype="Data", insert_after="batch_id", reqd=1, in_list_view=1, in_standard_filter=1, search_index=1, read_only=1, no_copy=1),
				dict(fieldname="fdirt_status", label="Status", fieldtype="Data", insert_after="fdirt_supplier_batch_code", in_standard_filter=1, **ro),
				dict(fieldname="fdirt_best_before", label="Best-before date", fieldtype="Date", insert_after="expiry_date", read_only=1),
				dict(fieldname="fdirt_first_received", label="First received", fieldtype="Date", insert_after="fdirt_best_before", **ro),
				dict(fieldname="fdirt_identity", label="Identity", fieldtype="Data", insert_after="fdirt_first_received", hidden=1, unique=1, **ro),
			],
			"Sales Order": [
				dict(fieldname="fdirt_status", label="Order status", fieldtype="Select", options="Draft\nPending\nPartially Dispatched\nFully Dispatched\nCancelled", default="Draft", insert_after="customer_name", in_standard_filter=1, allow_on_submit=1, **ro),
				dict(fieldname="fdirt_reallocate", label="Needs reallocation", fieldtype="Check", insert_after="fdirt_status", in_standard_filter=1, allow_on_submit=1, **ro),
				dict(fieldname="fdirt_progress", label="Progress", fieldtype="HTML", insert_after="items"),
			],
			"Sales Order Item": [
				dict(fieldname="fdirt_reserved", label="Reserved", fieldtype="Float", precision="3", insert_after="qty", allow_on_submit=1, **ro),
				dict(fieldname="fdirt_unallocated", label="Unallocated", fieldtype="Float", precision="3", insert_after="fdirt_reserved", allow_on_submit=1, **ro),
				dict(fieldname="fdirt_dispatched", label="Dispatched", fieldtype="Float", precision="3", insert_after="fdirt_unallocated", allow_on_submit=1, **ro),
				dict(fieldname="fdirt_outstanding", label="Outstanding", fieldtype="Float", precision="3", insert_after="fdirt_dispatched", allow_on_submit=1, **ro),
			],
			"Purchase Receipt": [
				dict(fieldname="fdirt_expected_qty", label="Expected quantity", fieldtype="Float", precision="3", insert_after="supplier_delivery_note", **ro),
				dict(fieldname="fdirt_difference", label="Difference (expected less received)", fieldtype="Float", precision="3", insert_after="fdirt_expected_qty", **ro),
			],
			"Delivery Note": [
				dict(fieldname="fdirt_reason", label="Return reason", fieldtype="Small Text", insert_after="customer_name", **ro),
				dict(fieldname="fdirt_order_status", label="Order status after dispatch", fieldtype="Data", insert_after="fdirt_reason", allow_on_submit=1, **ro),
			],
			"Stock Entry": [
				dict(fieldname="fdirt_kind", label="Movement", fieldtype="Data", insert_after="stock_entry_type", in_list_view=1, in_standard_filter=1, **ro),
				dict(fieldname="fdirt_from", label="From", fieldtype="Link", options="Warehouse", insert_after="fdirt_kind", **ro),
				dict(fieldname="fdirt_to", label="To", fieldtype="Link", options="Warehouse", insert_after="fdirt_from", **ro),
				dict(fieldname="fdirt_authorised_by", label="Move of held stock authorised by", fieldtype="Link", options="User", insert_after="fdirt_to", **ro),
				dict(fieldname="fdirt_hold", label="Hold moved", fieldtype="Link", options="Stock Hold", insert_after="fdirt_authorised_by", hidden=1, allow_on_submit=1, **ro),
			],
		},
		ignore_validate=True,
	)


def company():
	"""ERPNext can't run without a company, even though v1 does no accounting."""
	from erpnext.setup.setup_wizard.operations import install_fixtures

	if not frappe.db.exists("Item Group", "All Item Groups"):
		install_fixtures.install("Guyana")
	year = frappe.utils.getdate().year
	for y in (year - 1, year, year + 1):
		if not frappe.db.exists("Fiscal Year", str(y)):
			frappe.get_doc({"doctype": "Fiscal Year", "year": str(y), "year_start_date": f"{y}-01-01", "year_end_date": f"{y}-12-31"}).insert(ignore_permissions=True)
	if frappe.db.exists("Currency", "GYD"):
		frappe.db.set_value("Currency", "GYD", "enabled", 1)
	frappe.get_doc({
		"doctype": "Company", "company_name": COMPANY, "abbr": ABBR, "default_currency": "GYD", "country": "Guyana",
		"create_chart_of_accounts_based_on": "Standard Template", "chart_of_accounts": "Standard", "enable_perpetual_inventory": 0,
	}).insert(ignore_permissions=True)
	install_fixtures.install_defaults(frappe._dict(company_name=COMPANY, currency="GYD", country="Guyana", bank_account=None))


def settings():
	def put(doctype, **values):
		meta = frappe.get_meta(doctype)
		for field, value in values.items():
			if meta.has_field(field):
				frappe.db.set_single_value(doctype, field, value)

	frappe.db.set_value("Company", COMPANY, "enable_perpetual_inventory", 0)
	put("Global Defaults", default_company=COMPANY, default_currency="GYD", country="Guyana")
	frappe.db.set_default("company", COMPANY)
	frappe.db.set_default("currency", "GYD")
	# 4 because ERPNext locks on the attempt after this number: the fifth wrong password locks.
	put(
		"System Settings", setup_complete=1, country="Guyana", language="en", time_zone="America/Guyana", date_format="dd-mm-yyyy",
		time_format="HH:mm", currency="GYD", session_expiry="00:20", allow_consecutive_login_attempts=4, allow_login_after_fail=900,
		enable_password_policy=1, minimum_password_score=2, disable_user_pass_login=0, deny_multiple_sessions=0,
		enable_onboarding=0, enable_telemetry=0,
	)
	put("System Settings", default_app="fdirt")
	# Forms read these from the defaults, which only follow when the settings page itself is saved.
	for key in ("date_format", "time_format", "time_zone", "currency", "country", "session_expiry", "default_app"):
		frappe.db.set_default(key, frappe.db.get_single_value("System Settings", key))
	for key, value in (("supp_master_name", "Naming Series"), ("cust_master_name", "Naming Series"), ("item_naming_by", "Item Code"), ("stock_uom", "Unit")):
		frappe.db.set_default(key, value)
	for app in ("frappe", "erpnext"):
		if frappe.db.exists("Installed Application", {"app_name": app}):
			frappe.db.set_value("Installed Application", {"app_name": app}, "is_setup_complete", 1)
	put(
		"Stock Settings", enable_serial_and_batch_no_for_item=1, auto_create_serial_and_batch_bundle_for_outward=0, enable_stock_reservation=1, allow_partial_reservation=1, auto_reserve_stock=0, auto_reserve_serial_and_batch=0,
		use_serial_batch_fields=1, allow_negative_stock=0, allow_negative_stock_for_batch=0, item_naming_by="Item Code", valuation_method="FIFO",
		over_delivery_receipt_allowance=0, auto_indent=0, disable_serial_no_and_batch_selector=1, stock_uom="Unit",
		pick_serial_and_batch_based_on="Expiry", auto_insert_price_list_rate_if_missing=0, allow_existing_serial_no=0,
	)
	put("Buying Settings", supp_master_name="Naming Series", po_required="No", pr_required="No", maintain_same_rate=0)
	put(
		"Selling Settings", cust_master_name="Naming Series", so_required="No", dn_required="No", allow_multiple_items=1,
		maintain_same_sales_rate=0, validate_selling_price=0, sales_update_frequency="Daily", editable_price_list_rate=0, allow_zero_qty_in_sales_order=0,
	)
	put("Accounts Settings", check_supplier_invoice_uniqueness=0)
	for doctype, series in (("Sales Order", "ORD-.####"), ("Supplier", "SUP-.###"), ("Customer", "CUST-.###"), ("Purchase Receipt", "REC-.####"), ("Delivery Note", "DSP-.####"), ("Stock Entry", "MOV-.####")):
		make_property_setter(doctype, "naming_series", "options", series, "Text", validate_fields_for_doctype=False)
		make_property_setter(doctype, "naming_series", "default", series, "Text", validate_fields_for_doctype=False)
	frappe.clear_cache()


def uoms():
	for name in ("Bag", "Case", "Carton", "Unit", "Box", "Tray", "Kg", "Litre"):
		if not frappe.db.exists("UOM", name):
			frappe.get_doc({"doctype": "UOM", "uom_name": name, "must_be_whole_number": int(name not in ("Kg", "Litre"))}).insert(ignore_permissions=True)
		elif name not in ("Kg", "Litre"):
			frappe.db.set_value("UOM", name, "must_be_whole_number", 1)
	if not frappe.db.exists("Item Group", "Products"):
		frappe.get_doc({"doctype": "Item Group", "item_group_name": "Products", "parent_item_group": "All Item Groups"}).insert(ignore_permissions=True)


def locations():
	root = frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 1, "parent_warehouse": ("is", "not set")}) or frappe.db.get_value("Warehouse", {"company": COMPANY, "is_group": 1})
	for name in LOCATIONS:
		if not frappe.db.exists("Warehouse", f"{name} - {ABBR}"):
			frappe.get_doc({"doctype": "Warehouse", "warehouse_name": name, "company": COMPANY, "parent_warehouse": root, "fdirt_location": 1}).insert(ignore_permissions=True)
	if not frappe.db.exists("Warehouse Type", "Transit"):
		frappe.get_doc({"doctype": "Warehouse Type", "name": "Transit"}).insert(ignore_permissions=True)
	transit = f"Goods In Transit - {ABBR}"
	if not frappe.db.exists("Warehouse", transit):
		frappe.get_doc({"doctype": "Warehouse", "warehouse_name": "Goods In Transit", "company": COMPANY, "parent_warehouse": root, "warehouse_type": "Transit"}).insert(ignore_permissions=True)
	frappe.db.set_value("Warehouse", transit, {"fdirt_location": 0, "warehouse_type": "Transit"})
	for name in ("Stores", "Work In Progress", "Finished Goods"):
		if frappe.db.exists("Warehouse", f"{name} - {ABBR}"):
			frappe.db.set_value("Warehouse", f"{name} - {ABBR}", {"disabled": 1, "fdirt_location": 0})
	frappe.db.set_value("Warehouse", root, "fdirt_location", 0)


# ------------------------------------------------------------------ permissions
READ = ("read", "select", "report", "print")
EDIT = (*READ, "write", "create")


def grant(doctype, role, rights, level=0):
	add_permission(doctype, role, level)
	for right in ("read", "select", "report", "print", "write", "create", "delete", "submit", "cancel", "export", "email", "share", "import", "amend"):
		if level and right not in ("read", "write"):
			continue
		update_permission_property(doctype, role, level, right, int(right in rights), validate=False)


def permissions():
	everyone = (WAREHOUSE, ORDERS, RECALL, MANAGER, ADMIN, EXECUTIVE)
	editors = (MANAGER, ADMIN, EDITOR)
	for doctype in ("Item", "Supplier", "Warehouse", "Batch", "UOM", "Item Group", "Company", "Currency", "Price List", "Supplier Group", "Customer Group", "Territory", "Fiscal Year"):
		for role in (*everyone, EDITOR):
			grant(doctype, role, (*READ, "export") if role in (MANAGER, ADMIN) or doctype == "Batch" and role != EDITOR else READ)
	for role in editors:
		for doctype in ("Item", "Supplier"):
			grant(doctype, role, (*EDIT, "delete", "export"))
	for role in (MANAGER, ADMIN):
		grant("Warehouse", role, (*EDIT, "export"))
	# Warehouse staff never see customer records (FR-091).
	for role in (ORDERS, RECALL, MANAGER, ADMIN, EXECUTIVE, EDITOR):
		may_edit = role in (ORDERS, MANAGER, ADMIN, EDITOR)
		grant("Customer", role, (*EDIT, *(("delete",) if role in editors else ())) if may_edit else READ)
		if role != EXECUTIVE:
			grant("Customer", role, ("read", "write") if may_edit else ("read",), level=1)
	for role in (ORDERS, MANAGER):
		grant("Sales Order", role, (*EDIT, "submit", "cancel", "delete", "export"))
	for role in (RECALL, ADMIN, EXECUTIVE):
		grant("Sales Order", role, (*READ, "export"))
	for role in (ORDERS, RECALL, MANAGER, ADMIN, EXECUTIVE):
		grant("Delivery Note", role, (*READ, "export"))
	for role in everyone:
		for doctype in ("Purchase Receipt", "Stock Entry", "Stock Ledger Entry"):
			grant(doctype, role, (*READ, "export"))
	for role in (ORDERS, RECALL, MANAGER, ADMIN):
		grant("Stock Reservation Entry", role, READ)
	for role in (MANAGER, ADMIN):
		grant("User", role, READ if role == MANAGER else (*EDIT, "delete"))
	grant("Location Assignment", ADMIN, (*EDIT, "delete", "export"))


# ------------------------------------------------------------------ forms
KEEP = {
	"Item": "naming_series item_code item_name item_group stock_uom disabled fdirt_expiry_required fdirt_storage_notes description image",
	"Supplier": "naming_series supplier_name fdirt_contact_name fdirt_phone fdirt_email fdirt_address disabled supplier_group",
	"Customer": "naming_series customer_name fdirt_contact_name fdirt_phone fdirt_email fdirt_address disabled",
	"Sales Order": "customer customer_name fdirt_status fdirt_reallocate transaction_date delivery_date set_warehouse items fdirt_progress",
	"Batch": "batch_id item item_name supplier fdirt_supplier_batch_code fdirt_status expiry_date fdirt_best_before fdirt_first_received stock_uom",
	"Purchase Receipt": "supplier supplier_name supplier_delivery_note fdirt_expected_qty fdirt_difference posting_date posting_time items remarks",
	"Delivery Note": "customer customer_name posting_date posting_time is_return return_against fdirt_reason fdirt_order_status items",
	"Stock Entry": "stock_entry_type fdirt_kind fdirt_from fdirt_to fdirt_authorised_by outgoing_stock_entry posting_date posting_time items remarks",
	"Warehouse": "warehouse_name fdirt_location disabled",
}
GRID = {
	"Sales Order Item": {"item_code": 3, "item_name": 0, "qty": 1, "fdirt_reserved": 1, "fdirt_unallocated": 1, "fdirt_dispatched": 1, "fdirt_outstanding": 1, "warehouse": 2},
	"Purchase Receipt Item": {"item_code": 3, "batch_no": 3, "qty": 2, "warehouse": 2},
	"Delivery Note Item": {"item_code": 3, "batch_no": 2, "qty": 1, "warehouse": 2, "against_sales_order": 2},
	"Stock Entry Detail": {"item_code": 3, "batch_no": 2, "qty": 1, "s_warehouse": 2, "t_warehouse": 2},
}
ROW_KEEP = "item_code item_name qty uom stock_uom warehouse s_warehouse t_warehouse batch_no against_sales_order delivery_date fdirt_reserved fdirt_unallocated fdirt_dispatched fdirt_outstanding"
LAYOUT = ("Section Break", "Column Break", "Tab Break")


def forms():
	"""ERPNext's forms carry accounting, pricing and tax fields that v1 doesn't use. Hide them."""
	for doctype, keep in KEEP.items():
		_hide(doctype, set(keep.split()))
	for doctype, columns in GRID.items():
		_hide(doctype, set(ROW_KEEP.split()))
		for df in frappe.get_meta(doctype).fields:
			wanted = columns.get(df.fieldname, 0)
			if bool(df.in_list_view) != bool(wanted):
				make_property_setter(doctype, df.fieldname, "in_list_view", int(bool(wanted)), "Check", validate_fields_for_doctype=False)
			if wanted:
				make_property_setter(doctype, df.fieldname, "columns", wanted, "Int", validate_fields_for_doctype=False)
	labels = (
		("Item", "item_code", "SKU"), ("Item", "item_name", "Product name"), ("Item", "stock_uom", "Unit of measure"), ("Item", "disabled", "Inactive"),
		("Supplier", "disabled", "Inactive"), ("Customer", "disabled", "Inactive"), ("Customer", "customer_name", "Business name"),
		("Sales Order", "set_warehouse", "Supply from location"), ("Sales Order", "delivery_date", "Requested delivery date"), ("Sales Order", "transaction_date", "Order date"),
		("Sales Order Item", "item_code", "Product"), ("Sales Order Item", "warehouse", "Location"), ("Sales Order Item", "qty", "Ordered"),
		("Batch", "item", "Product"), ("Batch", "batch_id", "Batch"), ("Purchase Receipt", "supplier_delivery_note", "Delivery reference"), ("Purchase Receipt", "posting_date", "Received date"),
		("Delivery Note", "posting_date", "Dispatch date"), ("Delivery Note Item", "against_sales_order", "Order"), ("Warehouse", "warehouse_name", "Location name"),
	)
	for doctype, field in (("Sales Order", "set_warehouse"), ("Purchase Receipt", "supplier"), ("Purchase Receipt", "supplier_delivery_note"), ("Purchase Receipt", "posting_date"), ("Delivery Note", "customer"), ("Delivery Note", "posting_date"), ("Stock Entry", "posting_date"), ("Stock Entry", "fdirt_from"), ("Stock Entry", "fdirt_to"), ("Item", "stock_uom"), ("Batch", "item"), ("Batch", "expiry_date")):
		make_property_setter(doctype, field, "in_list_view", 1, "Check", validate_fields_for_doctype=False)
	for doctype, field, label in labels:
		make_property_setter(doctype, field, "label", label, "Data", validate_fields_for_doctype=False)
	make_property_setter("Item", "fdirt_expiry_required", "default", "1", "Text", validate_fields_for_doctype=False)
	make_property_setter("Sales Order", "set_warehouse", "reqd", 1, "Check", validate_fields_for_doctype=False)
	make_property_setter("Sales Order", "delivery_date", "reqd", 1, "Check", validate_fields_for_doctype=False)
	make_property_setter("Item", "item_name", "reqd", 1, "Check", validate_fields_for_doctype=False)
	# The form doesn't show this one, so it must fill itself in or no product could be saved.
	make_property_setter("Item", "item_group", "default", "Products", "Text", validate_fields_for_doctype=False)
	for field in ("item", "supplier", "expiry_date"):
		make_property_setter("Batch", field, "read_only", 1, "Check", validate_fields_for_doctype=False)
	for doctype in ("Item", "Supplier", "Customer", "Batch", "Warehouse"):
		make_property_setter(doctype, None, "quick_entry", 0, "Check", for_doctype=True, validate_fields_for_doctype=False)
		make_property_setter(doctype, None, "allow_rename", 0, "Check", for_doctype=True, validate_fields_for_doctype=False)
	for doctype, title, search in (("Warehouse", "warehouse_name", None), ("Customer", "customer_name", None), ("Supplier", "supplier_name", None), ("Item", "item_name", None), ("Batch", None, "fdirt_supplier_batch_code,item,supplier,fdirt_status")):
		if title:
			make_property_setter(doctype, None, "title_field", title, "Data", for_doctype=True, validate_fields_for_doctype=False)
			make_property_setter(doctype, None, "show_title_field_in_link", int(doctype != "Item"), "Check", for_doctype=True, validate_fields_for_doctype=False)
		if search:
			make_property_setter(doctype, None, "search_fields", search, "Data", for_doctype=True, validate_fields_for_doctype=False)


def _hide(doctype, keep):
	"""Hide each field that isn't kept, and each section or tab left with nothing in it."""
	fields = frappe.get_meta(doctype).fields
	used, tab, section = set(), None, None
	for df in fields:
		if df.fieldtype == "Tab Break":
			tab, section = df.fieldname, None
		elif df.fieldtype == "Section Break":
			section = df.fieldname
		elif df.fieldname in keep:
			used |= {tab, section}
	for df in fields:
		if df.fieldtype == "Column Break":
			continue
		show = df.fieldname in (used if df.fieldtype in LAYOUT else keep)
		if not show and not df.hidden:
			make_property_setter(doctype, df.fieldname, "hidden", 1, "Check", validate_fields_for_doctype=False)
		elif show and df.hidden and df.fieldtype not in LAYOUT:
			make_property_setter(doctype, df.fieldname, "hidden", 0, "Check", validate_fields_for_doctype=False)
		for flag in ("in_list_view", "in_standard_filter"):
			if not show and df.get(flag):
				make_property_setter(doctype, df.fieldname, flag, 0, "Check", validate_fields_for_doctype=False)
		if show and df.fieldtype == "Section Break" and df.collapsible:
			make_property_setter(doctype, df.fieldname, "collapsible", 0, "Check", validate_fields_for_doctype=False)


# ------------------------------------------------------------------ database rules
def triggers():
	"""History stays put even for someone who gets past the app (FR-096, NFR-SEC4)."""
	refuse = "signal sqlstate '45000' set message_text = 'History can not be changed or deleted'"
	rules = []
	for table in ("Audit Entry", "Denied Request"):
		slug = table.lower().replace(" ", "_")
		rules += [(f"fdirt_{slug}_u", f"before update on `tab{table}` for each row {refuse}"), (f"fdirt_{slug}_d", f"before delete on `tab{table}` for each row {refuse}")]
	same = " and ".join(f"new.{c} <=> old.{c}" for c in ("name", "item_code", "warehouse", "actual_qty", "voucher_type", "voucher_no", "posting_date", "is_cancelled", "serial_and_batch_bundle"))
	rules += [
		("fdirt_sle_d", f"before delete on `tabStock Ledger Entry` for each row {refuse}"),
		("fdirt_sle_u", f"before update on `tabStock Ledger Entry` for each row begin if old.docstatus = 1 and not ({same}) then {refuse}; end if; end"),
		("fdirt_sbe_d", f"before delete on `tabSerial and Batch Entry` for each row begin if old.parenttype = 'Serial and Batch Bundle' and old.docstatus = 1 then {refuse}; end if; end"),
		("fdirt_sbe_u", f"before update on `tabSerial and Batch Entry` for each row begin if old.parenttype = 'Serial and Batch Bundle' and old.docstatus = 1 and not (new.batch_no <=> old.batch_no and new.qty <=> old.qty and new.warehouse <=> old.warehouse and new.parent <=> old.parent) then {refuse}; end if; end"),
	]
	for name, body in rules:
		frappe.db.sql_ddl(f"drop trigger if exists {name}")
		frappe.db.sql_ddl(f"create trigger {name} {body}")
