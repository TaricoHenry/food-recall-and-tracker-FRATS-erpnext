app_name = "fdirt"
app_title = "Food Recall Tracker"
app_publisher = "G17"
app_description = "Food Distributor Inventory and Recall Tracker"
app_email = "admin@example.com"
app_license = "gpl-3.0"
app_logo_url = "/assets/fdirt/images/logo.svg"
app_home = "/desk/recall-dashboard"
required_apps = ["erpnext"]

add_to_apps_screen = [
	{"name": "fdirt", "logo": "/assets/fdirt/images/logo.svg", "title": "Food Recall Tracker", "route": "/desk/recall-dashboard", "sequence_id": 1}
]

app_include_js = ["/assets/fdirt/js/fdirt.js"]
app_include_css = ["/assets/fdirt/css/fdirt.css"]
doctype_js = {"Sales Order": "public/js/sales_order.js", "Item": "public/js/item.js", "Batch": "public/js/batch.js"}
doctype_list_js = {"Sales Order": "public/js/sales_order_list.js", **{d: "public/js/lists.js" for d in ("Batch", "Delivery Note", "Purchase Receipt", "Stock Entry")}}
# Reports remember who made them; exports say so in the file (FR-085, FR-087).
_reports = {"frappe.desk.query_report.run": "fdirt.reports.run", "frappe.desk.query_report.export_query": "fdirt.reports.export_query"}
# ERPNext's own ways to close, hold or edit a confirmed order skip our checks.
override_whitelisted_methods = _reports | {
	method: "fdirt.guards.use_our_buttons"
	for method in (
		"erpnext.selling.doctype.sales_order.sales_order.update_status",
		"erpnext.selling.doctype.sales_order.sales_order.close_or_unclose_sales_orders",
		"erpnext.controllers.accounts_controller.update_child_qty_rate",
		"erpnext.stock.doctype.delivery_note.delivery_note.update_delivery_note_status",
		"erpnext.stock.doctype.purchase_receipt.purchase_receipt.update_purchase_receipt_status",
	)
}

after_install = "fdirt.setup.install.run"
after_migrate = "fdirt.setup.install.run"
extend_bootinfo = "fdirt.api.boot"

before_request = ["fdirt.audit.before_request"]
after_request = ["fdirt.audit.after_request"]

scheduler_events = {"daily": ["fdirt.orders.nightly"]}

permission_query_conditions = {"Audit Entry": "fdirt.audit.query_conditions"}
has_permission = {"Audit Entry": "fdirt.audit.has_permission"}

extend_doctype_class = {
	**{d: ["fdirt.extend.RecordsExpiredStock"] for d in ("Purchase Receipt", "Stock Entry", "Delivery Note")},
	"Sales Order": ["fdirt.extend.TakesTurns"],
	"Serial and Batch Bundle": ["fdirt.extend.WrittenByServices"],
}

_record = "fdirt.audit.record"
_history = {"after_insert": _record, "on_update": _record, "on_trash": _record}
_submitted = {**_history, "on_submit": _record, "on_cancel": _record, "on_update_after_submit": _record}
_decision = {
	"after_insert": _record,
	"on_update": _record,
	"before_save": "fdirt.guards.service_only",
	"on_trash": "fdirt.guards.keep",
	"before_rename": "fdirt.guards.keep_name",
}
_voucher = {
	**_submitted,
	"before_insert": "fdirt.guards.stock_voucher",
	"before_submit": "fdirt.guards.stock_voucher",
	"before_cancel": "fdirt.guards.no_cancel",
	"on_trash": "fdirt.guards.keep",
}
_closed_door = {"before_insert": "fdirt.guards.stock_voucher", "before_submit": "fdirt.guards.stock_voucher"}
_log = {"validate": "fdirt.guards.append_only", "on_trash": "fdirt.guards.keep", "before_rename": "fdirt.guards.keep_name"}

doc_events = {
	"Item": {
		**_history,
		"before_insert": "fdirt.guards.item_before_insert",
		"before_validate": "fdirt.guards.item_before_validate",
		"validate": "fdirt.guards.item_validate",
		"on_update": ["fdirt.guards.item_on_update", _record],
		"before_rename": "fdirt.guards.keep_name",
	},
	"Supplier": {**_history, "validate": "fdirt.guards.supplier_validate", "before_rename": "fdirt.guards.keep_name"},
	"Customer": {**_history, "before_rename": "fdirt.guards.keep_name"},
	"Warehouse": {**_history, "validate": "fdirt.guards.warehouse_validate", "before_rename": "fdirt.guards.keep_name"},
	"Batch": {
		"after_insert": _record,
		"on_update": _record,
		"before_validate": "fdirt.guards.batch_before_validate",
		"on_trash": "fdirt.guards.keep",
		"before_rename": "fdirt.guards.keep_name",
	},
	"Sales Order": {
		**_submitted,
		"before_validate": "fdirt.orders.before_validate",
		"validate": "fdirt.orders.validate",
		"before_submit": "fdirt.orders.before_submit",
		"on_submit": ["fdirt.orders.on_submit", _record],
		"before_cancel": "fdirt.orders.before_cancel",
		"on_cancel": ["fdirt.orders.on_cancel", _record],
		"on_trash": ["fdirt.orders.on_trash", _record],
		"on_update_after_submit": ["fdirt.orders.on_update_after_submit", _record],
		"before_rename": "fdirt.guards.keep_name",
	},
	"Purchase Receipt": _voucher,
	"Stock Entry": _voucher,
	"Delivery Note": _voucher,
	# ERPNext has other ways to move stock. None of them check our rules, so they are closed.
	"Stock Reconciliation": _closed_door,
	"Sales Invoice": _closed_door,
	"Purchase Invoice": _closed_door,
	"POS Invoice": _closed_door,
	"Stock Reservation Entry": {**_closed_door, "before_cancel": "fdirt.guards.stock_voucher", "on_trash": "fdirt.guards.keep"},
	"Stock Ledger Entry": {"before_insert": "fdirt.guards.stock_ledger_entry", "on_trash": "fdirt.guards.keep"},
	"Location Assignment": {
		"validate": "fdirt.guards.assignment_validate",
		"on_update": ["fdirt.guards.assignment_changed", _record],
		"after_insert": _record,
		"on_trash": ["fdirt.guards.assignment_changed", _record],
	},
	"User": {"after_insert": _record, "on_update": _record, "on_trash": _record},
	"Batch Issue": _decision,
	"Recall Reversal": _decision,
	"Recall Report": _decision,
	"Stock Hold": _decision,
	"Stock Adjustment": _decision,
	"Transfer Discrepancy": _decision,
	"Investigation Note": _decision,
	"Audit Entry": _log,
	"Denied Request": _log,
}

# History names what it is about, but must not stop an administrator from removing a role. The entry itself stays.
ignore_links_on_delete = ["Audit Entry", "Denied Request"]
